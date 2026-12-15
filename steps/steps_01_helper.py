from rich.console import Console
from rich.table import Table


def print_grade_summary(console: Console, results: list[dict]) -> None:
    table = Table(title="Eval Comparison")
    table.add_column("Mode")
    table.add_column("Task")
    table.add_column("Score")
    table.add_column("Passed")
    table.add_column("Turns")
    table.add_column("Cost ($)")
    table.add_column("Failed Checks")

    for r in results:
        grade = r["grade"]
        failed = [c.name for c in grade.checks if not c.passed]
        status = "[green]PASS[/green]" if grade.passed else "[red]FAIL[/red]"
        table.add_row(
            r["mode"],
            r["task_id"],
            f"{grade.score}/{grade.max_score}",
            status,
            str(r["turns"]),
            f"${r['cost_usd']:.5f}",
            ", ".join(failed) if failed else "-",
        )

    console.print(table)
