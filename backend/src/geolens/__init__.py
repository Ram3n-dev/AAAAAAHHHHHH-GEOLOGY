"""GeoLens: ранжирование перспективности территорий (PoC)."""

from .folds import fold_report, make_block_folds
from .grid import label_clusters, parse_band_groups, stack_to_table, table_qa
from .metrics import (
    deposit_ranks_in_test_fold,
    random_budget,
    success_auc,
    success_curve,
    summarize_folds,
    tie_aware_topk,
)
from .calibration import Calibrator, add_percentiles, calibrate_cv, calibration_metrics, calibration_table, percentile_rank
from .models import LogisticModel, WoEModel
from .prospectivity import BoostingGAMModel, GlobalWoEModel
from .serving import check_additivity, explain_tree_cell, load_tree_model, score_tree
from .protocol import prepare_table, resolve_features, run_protocol
from .trees import RandomForestModel, XGBoostModel, load_fitted, save_fitted
from .tune import RF_SPACE, XGB_SPACE, AutoTuneModel, search
from .stability import leave_one_deposit_out, stability_summary
from .validation import run_spatial_cv, run_spatial_oof, save_outputs, split_fold
from .woe import (
    FOLD,
    TARGET,
    coverage_audit,
    explain_cell,
    fit_woe,
    load_model,
    save_model,
    score_woe,
    woe_contributions,
)

__all__ = [
    "FOLD", "TARGET", "LogisticModel", "WoEModel", "RandomForestModel", "XGBoostModel", "GlobalWoEModel", "BoostingGAMModel",
    "check_additivity", "explain_tree_cell", "load_tree_model", "score_tree",
    "Calibrator", "add_percentiles", "calibrate_cv", "calibration_metrics", "calibration_table", "percentile_rank",
    "AutoTuneModel", "RF_SPACE", "XGB_SPACE", "search", "prepare_table", "resolve_features", "load_fitted", "save_fitted",
    "coverage_audit", "deposit_ranks_in_test_fold", "explain_cell", "fit_woe", "fold_report",
    "label_clusters", "leave_one_deposit_out", "load_model", "make_block_folds",
    "parse_band_groups", "random_budget", "run_protocol", "run_spatial_cv", "run_spatial_oof",
    "save_model", "save_outputs", "score_woe", "split_fold", "stability_summary",
    "stack_to_table", "success_auc", "success_curve", "summarize_folds", "table_qa", "tie_aware_topk", "woe_contributions",
]
