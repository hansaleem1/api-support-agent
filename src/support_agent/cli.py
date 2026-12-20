"""Command-line interface: ``support diagnose | batch | eval | mock``."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer

from . import __version__
from .agent import SupportAgent, render_reply
from .batch import run_batch
from .batch import to_json as batch_json
from .batch import to_markdown as batch_markdown
from .evals import evaluate, to_markdown, write_results
from .mock_api.runner import MockServer
from .providers import get_provider
from .tickets import Ticket, extract_artifact, load_ticket, load_tickets

app = typer.Typer(
    add_completion=False, no_args_is_help=True, help="API integration support agent for LLM APIs."
)

ProviderOpt = typer.Option(
    None,
    "--provider",
    "-p",
    help="openai | mistral | anthropic | stub (default: $SUPPORT_AGENT_PROVIDER or openai; stub if no key)",
)
ModelOpt = typer.Option(None, "--model", "-m", help="Override the provider's model.")


def _read_input(source: Optional[str], text: Optional[str]) -> Ticket:
    if text is None and source and source != "-" and Path(source).suffix in (".yaml", ".yml"):
        return load_ticket(source)
    raw = (
        text
        if text is not None
        else (sys.stdin.read() if source in (None, "-") else Path(source).read_text())
    )
    first = raw.strip().splitlines()[0] if raw.strip() else "Pasted ticket"
    return Ticket(id="adhoc", title=first[:80], customer_message=raw, artifact=extract_artifact(raw))


@app.command()
def diagnose(
    source: Optional[str] = typer.Argument(
        None, help="Ticket YAML, or a text file with a pasted curl/code/error ('-' = stdin)."
    ),
    text: Optional[str] = typer.Option(None, "--text", "-t", help="Pasted text inline."),
    provider: Optional[str] = ProviderOpt,
    model: Optional[str] = ModelOpt,
    as_json: bool = typer.Option(False, "--json", help="Print the diagnosis as JSON."),
) -> None:
    """Reproduce a failing request in the sandbox and write a support reply."""
    ticket = _read_input(source, text)
    with MockServer() as mock:
        d = SupportAgent(get_provider(provider, model), mock.url).run(ticket)
    typer.echo(json.dumps(d.to_dict(), indent=2) if as_json else render_reply(ticket, d))


@app.command()
def batch(
    path: Path = typer.Argument(..., help="Folder of YAML tickets or a CSV export."),
    out: Path = typer.Option(Path("reports/recurring_issues.md"), "--out", "-o"),
    provider: Optional[str] = ProviderOpt,
    model: Optional[str] = ModelOpt,
    limit: Optional[int] = typer.Option(None, help="Only process the first N tickets."),
) -> None:
    """Diagnose many tickets and write a recurring-issues report for Product."""
    tickets = load_tickets(path)[:limit]

    def progress(i: int, n: int, t: Ticket, d) -> None:
        typer.echo(f"[{i}/{n}] {t.id}: {d.cause}", err=True)

    with MockServer() as mock:
        clusters = run_batch(SupportAgent(get_provider(provider, model), mock.url), tickets, progress)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(batch_markdown(clusters, str(path)))
    out.with_suffix(".json").write_text(json.dumps(batch_json(clusters), indent=2) + "\n")
    typer.echo(f"Wrote {out} and {out.with_suffix('.json')}")


@app.command("eval")
def eval_cmd(
    tickets_dir: Path = typer.Argument(Path("tickets"), help="Folder of labelled tickets."),
    provider: Optional[str] = ProviderOpt,
    model: Optional[str] = ModelOpt,
    out: Path = typer.Option(Path("eval_results"), "--out", "-o"),
    min_accuracy: float = typer.Option(0.0, help="Exit 1 if diagnosis accuracy is lower."),
    min_fix_rate: float = typer.Option(0.0, help="Exit 1 if fix success rate is lower."),
) -> None:
    """Score diagnosis accuracy and fix success on the labelled tickets."""
    tickets = load_tickets(tickets_dir)
    with MockServer() as mock:
        result = evaluate(SupportAgent(get_provider(provider, model), mock.url), tickets)
    jpath, mpath = write_results(result, out)
    typer.echo(to_markdown(result))
    typer.echo(f"Wrote {jpath} and {mpath}")
    s = result["summary"]
    if (s["diagnosis_accuracy"] or 0) < min_accuracy or (s["fix_success_rate"] or 0) < min_fix_rate:
        typer.echo("Eval below threshold.", err=True)
        raise typer.Exit(1)


@app.command()
def mock(
    port: int = typer.Option(8099, help="Port on 127.0.0.1."),
) -> None:
    """Run the mock LLM API on its own, e.g. to poke at it with curl."""
    import uvicorn

    from .mock_api.server import app as mock_app

    typer.echo(
        f"Mock API on http://127.0.0.1:{port} (try: curl http://127.0.0.1:{port}"
        "/v1/models -H 'Authorization: Bearer sk-test-valid')"
    )
    uvicorn.run(mock_app, host="127.0.0.1", port=port, log_level="info")


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
