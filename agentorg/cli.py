import click

from agentorg.version import __version__


@click.group()
def main():
    """agentorg — Multi-agent development system built on Claude Code."""
    pass


@main.command()
def init():
    """Initialise project files in the current directory."""
    from agentorg.init_flow import initialise

    initialise()


@main.command()
def run():
    """Validate objective.md, scaffold run, and hand off to CTO."""
    from agentorg.init_flow import run

    run()


@main.command()
def start():
    """Full flow: init, wait for objective.md, run, launch CTO."""
    from agentorg.init_flow import start

    start()


@main.command()
@click.argument("timestamp", required=False)
@click.option(
    "--from", "from_phase",
    type=click.Choice(
        ["research", "architect", "engineering", "devops"],
        case_sensitive=False,
    ),
    default=None,
    help="Force restart from a specific phase (discards later artifacts).",
)
def resume(timestamp, from_phase):
    """Resume a previous run from where it stopped."""
    from agentorg.init_flow import resume as resume_fn

    resume_fn(timestamp=timestamp, from_phase=from_phase)


@main.command()
@click.argument(
    "phase",
    type=click.Choice(
        ["research", "architect", "engineering", "devops"],
        case_sensitive=False,
    ),
)
@click.option(
    "--run-dir",
    default=".agentorg/runs/latest",
    help="Run directory to gate (defaults to the latest run).",
)
def gate(phase, run_dir):
    """Run a deterministic verification gate for a phase."""
    from agentorg.gates import run_gate

    result = run_gate(phase.lower(), run_dir=run_dir)
    click.echo(result.report())
    raise SystemExit(0 if result.passed else 1)


@main.command()
@click.option(
    "--run-dir",
    default=".agentorg/runs/latest",
    help="Run directory to audit (defaults to the latest run).",
)
def audit(run_dir):
    """Report per-agent write-boundary violations from the write-audit log."""
    from agentorg.audit import audit_run

    result = audit_run(run_dir=run_dir)
    click.echo(result.report())
    raise SystemExit(0 if not result.violations else 1)


@main.command()
def status():
    """Show the latest run's phase, blocker, and budget status (no LLM calls)."""
    from agentorg.status import status_report

    click.echo(status_report(project_root="."))


@main.command()
def doctor():
    """Check prerequisites and environment readiness."""
    from agentorg.init_flow import doctor

    doctor()


@main.command()
def version():
    """Print installed version."""
    click.echo(f"agentorg v{__version__}")
