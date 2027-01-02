from __future__ import annotations

import argparse, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_lg = sub.add_parser("langgraph")
    p_lg.add_argument("--query", required=True)
    p_lg.add_argument("--approve-hitl", action="store_true")
    p_lg.add_argument("--employee-id", default="EMP-101")
    p_lg.add_argument("--amount", type=float, default=15000.0)
    p_lg.add_argument("--reason", default="Квартальне виконання KPI")
    p_lg.add_argument("--reject-hitl", action="store_true")
    p_alt = sub.add_parser("alt")
    p_alt.add_argument("--query", required=True)
    sub.add_parser("mcp")
    sub.add_parser("test")
    args = parser.parse_args()
    if args.cmd == "mcp":
        subprocess.run([sys.executable, str(ROOT / "mcp_server.py")], check=True)
    elif args.cmd == "test":
        out = ROOT / "artifacts" / "pytest_output.txt"
        subprocess.run(f"PYTHONPATH=. {sys.executable} -m pytest -v | tee {out}", shell=True, cwd=ROOT, check=True)
    elif args.cmd == "langgraph":
        from graph_langgraph import run_langgraph_mas
        run_langgraph_mas(
            args.query,
            approve_hitl=args.approve_hitl,
            reject_hitl=args.reject_hitl,
            employee_id=args.employee_id,
            amount_uah=args.amount,
            reason=args.reason,
        )
    elif args.cmd == "alt":
        from team_alt import run_alt_mas
        run_alt_mas(args.query)

if __name__ == "__main__":
    main()
