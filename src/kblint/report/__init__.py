"""报告渲染：JSON、离线 HTML、修复队列 Markdown 与 SARIF。"""

from kblint.report.fix_queue import render_fix_queue
from kblint.report.html import render_html
from kblint.report.json_out import to_json
from kblint.report.sarif import to_sarif

__all__ = ["render_fix_queue", "render_html", "to_json", "to_sarif"]
