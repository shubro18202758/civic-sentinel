"""Evaluation entry point kept for compatibility: the implementation lives in civic/evaluation.py. Run: python -m civic eval"""

from civic.evaluation import accuracy, block, cohen_kappa, confusion, macro_f1, render_report, reviewer_agreement, run_eval  # noqa: F401
