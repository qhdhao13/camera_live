# -*- coding: utf-8 -*-
"""命令行入口：python3 master.py 图片... [--grade]"""
import os
import sys

from .critique import critique
from .grade import GRADE_PROFILES, grade_file

# ---------------------------------------------------------------------------
# 命令行自测
# ---------------------------------------------------------------------------
def _cli():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    do_grade = "--grade" in sys.argv
    if not args:
        print("用法: python3 master.py <图片...> [--grade]")
        return
    for p in args:
        res = critique(p)
        print("=" * 70)
        print(os.path.basename(p))
        print(res["critique"])
        if do_grade:
            prof = res.get("scene", "standard")
            outp = grade_file(p, prof if prof in GRADE_PROFILES else "standard")
            print("调色输出:", outp)


if __name__ == "__main__":
    _cli()


if __name__ == "__main__":
    _cli()
