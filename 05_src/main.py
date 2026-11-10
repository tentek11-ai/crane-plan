"""Desktop entry point with optional portable release diagnostics."""

import argparse
import importlib
import json
from pathlib import Path
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='КранПлан')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--headless-smoke', action='store_true')
    modes.add_argument('--gui-smoke', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.headless_smoke or args.gui_smoke:
        if args.output is None:
            parser.error('--output is required for smoke diagnostics')
        try:
            portable_smoke = importlib.import_module('crane_plan.portable_smoke')
            execute = (portable_smoke.run_headless_smoke if args.headless_smoke
                       else portable_smoke.run_gui_smoke)
            result = execute(args.output)
        except Exception as exc:
            print(f'Smoke diagnostics failed: {exc}', file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        return 0

    from crane_plan.app import run
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
