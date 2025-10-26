"""CLI entry point for Query Advisor."""

import os
from typing import Optional

import click
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from query_advisor.analyzer import QueryAnalyzer
from query_advisor.scanner import SlowQueryScanner
from query_advisor.agent import QueryAdvisorAgent

load_dotenv()
console = Console()


@click.group()
def cli():
    """Query Advisor - BigQuery performance analyzer with AI-powered recommendations."""
    pass


@cli.command()
@click.option("--threshold", "-t", default=60, help="Duration threshold in seconds")
@click.option("--limit", "-l", default=20, help="Maximum number of queries to return")
@click.option("--project", "-p", default=None, help="Google Cloud project ID")
def scan(threshold: int, limit: int, project: Optional[str]):
    """Scan for slow queries exceeding the duration threshold."""
    project_id = project or os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project_id:
        console.print("[red]Error: Project ID required. Set GOOGLE_CLOUD_PROJECT or use --project[/red]")
        return

    scanner = SlowQueryScanner(project_id)
    
    with console.status("Scanning for slow queries..."):
        queries = scanner.scan(threshold_seconds=threshold, limit=limit)

    if not queries:
        console.print(f"[green]No queries found exceeding {threshold}s threshold.[/green]")
        return

    table = Table(title=f"Slow Queries (>{threshold}s)")
    table.add_column("Job ID", style="cyan", no_wrap=True)
    table.add_column("Duration", style="magenta")
    table.add_column("Slot Hours", style="yellow")
    table.add_column("Bytes Processed", style="green")
    table.add_column("User", style="blue")

    for query in queries:
        table.add_row(
            query["job_id"][:40],
            f"{query['duration_seconds']:.1f}s",
            f"{query['slot_hours']:.2f}",
            _format_bytes(query["bytes_processed"]),
            query["user_email"].split("@")[0],
        )

    console.print(table)
    console.print(f"\n[dim]Use 'query-advisor analyze --job-id <JOB_ID>' for detailed analysis[/dim]")


@cli.command()
@click.option("--job-id", "-j", required=True, help="BigQuery job ID to analyze")
@click.option("--project", "-p", default=None, help="Google Cloud project ID")
def analyze(job_id: str, project: Optional[str]):
    """Analyze a specific query and get optimization recommendations."""
    project_id = project or os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project_id:
        console.print("[red]Error: Project ID required. Set GOOGLE_CLOUD_PROJECT or use --project[/red]")
        return

    analyzer = QueryAnalyzer(project_id)

    with console.status("Fetching query details..."):
        query_info = analyzer.get_query_details(job_id)

    if not query_info:
        console.print(f"[red]Error: Could not find job {job_id}[/red]")
        return

    console.print(Panel(query_info["query_text"][:500] + "..." if len(query_info["query_text"]) > 500 else query_info["query_text"], title="Query"))

    with console.status("Analyzing with Gemini..."):
        analysis = analyzer.analyze(query_info)

    console.print(Panel(analysis["bottleneck_explanation"], title="Bottleneck Analysis", style="yellow"))
    console.print(Panel(analysis["recommendations"], title="Optimization Recommendations", style="green"))

    if analysis.get("rewritten_query"):
        console.print(Panel(analysis["rewritten_query"], title="Suggested Query Rewrite", style="cyan"))


@cli.command()
@click.option("--project", "-p", default=None, help="Google Cloud project ID")
def chat(project: Optional[str]):
    """Start an interactive chat session for query optimization advice."""
    project_id = project or os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project_id:
        console.print("[red]Error: Project ID required. Set GOOGLE_CLOUD_PROJECT or use --project[/red]")
        return

    agent = QueryAdvisorAgent(project_id)
    
    console.print(Panel(
        "Welcome to Query Advisor! Ask me about slow queries, optimization strategies, "
        "or paste a query for analysis. Type 'exit' to quit.",
        title="Query Advisor Chat",
        style="blue"
    ))

    while True:
        try:
            user_input = console.input("\n[bold cyan]You:[/bold cyan] ").strip()
            if user_input.lower() in ("exit", "quit", "q"):
                console.print("[dim]Goodbye![/dim]")
                break
            if not user_input:
                continue

            with console.status("Thinking..."):
                response = agent.chat(user_input)

            console.print(f"\n[bold green]Advisor:[/bold green] {response}")

        except KeyboardInterrupt:
            console.print("\n[dim]Goodbye![/dim]")
            break


def _format_bytes(num_bytes: int) -> str:
    """Format bytes into human-readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} PB"


if __name__ == "__main__":
    cli()
