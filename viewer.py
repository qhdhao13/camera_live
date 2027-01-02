#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canon EOS 实时取景工作室 —— 启动入口（实现位于 cameralive/ 包）。"""
from cameralive.app import App


def main():
    App().root.mainloop()


if __name__ == "__main__":
    main()
