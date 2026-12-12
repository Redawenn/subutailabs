import inspect
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

try:
    import optuna
    from optuna.trial import TrialState
except Exception:  # pragma: no cover - runtime guard
    optuna = None
    TrialState = None

try:
    from settings import REPO_ROOT
    from logging_runtime import get_logger
except ModuleNotFoundError:
    from engine.settings import REPO_ROOT
    from engine.logging_runtime import get_logger

try:
    from .reporting import append_jsonl, build_optimization_history, build_param_importance, finalize_campaign_outputs
    from .search_space import (
        build_excluded_features,
        feature_count_by_timeframe,
        summarize_selection,
        suggest_subgroup_config,
    )
except ModuleNotFoundError:
    from engine.optimizer.reporting import append_jsonl, build_optimization_history, build_param_importance, finalize_campaign_outputs
    from engine.optimizer.search_space import (
        build_excluded_features,
        feature_count_by_timeframe,
        summarize_selection,
        suggest_subgroup_config,
    )


class CampaignRunner:
    def __init__(
        self,
        training_runner,
        logger=None,
        on_trial_event: Optional[Callable[[Dict[str, Any]], Optional[Awaitable[None]]]] = None,
    ):
        self.training_runner = training_runner
        self.logger = logger or get_logger(__name__)
        self.optimizer_root = Path(REPO_ROOT).resolve() / "artifacts" / "optimizer"
        self._on_trial_event = on_trial_event

    @staticmethod
    def _utc_now() -> datetime:
        return datetime.now(timezone.utc)

    @classmethod
    def _utc_now_str(cls) -> str:
        return cls._utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def _campaign_id(cls) -> str:
        return f"campaign_{cls._utc_now().strftime('%Y%m%dT%H%M%SZ')}"

    @staticmethod
    def _safe_float(value: Any, default: float = 0.0) -> float:
        try:
            return float(value)
        except Exception:
            return float(default)

    @staticmethod
    def _safe_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except Exception:
            return int(default)

    @staticmethod
    def _safe_trial_failure_reason(error: Any) -> str:
        raw = str(error or "").replace("\n", " ").replace("\r", " ").strip()
        lowered = raw.lower()
        if not lowered:
            return "Trial execution failed."
        if (
            ("feature ablation" in lowered and "active feature" in lowered)
        ):
            return "No active features remained after feature ablation."
        if ("dataset" in lowered and "path" in lowered) and (
            "not found" in lowered
            or "missing" in lowered
        ):
            return "Required dataset artifact was unavailable for this trial."
        if "out of memory" in lowered or "memoryerror" in lowered or "oom" in lowered:
            return "Trial stopped due to resource limits."
        if (
            "timeout" in lowered
            or "timed out" in lowered
        ):
            return "Trial timed out."
        return "Trial execution failed due to validation/runtime constraints."

    async def _emit_trial_event(
        self,
        *,
        event_type: str,
        message: str,
        progress_pct: int = 52,
    ) -> None:
        callback = self._on_trial_event
        if callback is None:
            return
        payload = {
            "step": "training",
            "event_type": str(event_type or "optimizer_trial_event"),
            "message": str(message or "Campaign trial update"),
            "progress_pct": int(max(0, min(100, progress_pct))),
        }
        try:
            maybe_result = callback(payload)
            if inspect.isawaitable(maybe_result):
                await maybe_result
        except Exception as emit_exc:
            self.logger.warning("Could not emit the optimizer trial event - error=%s", emit_exc)

    async def run(self, setup_args: Dict[str, Any]) -> Dict[str, Any]:
        if optuna is None or TrialState is None:
            raise ImportError(
                "The optuna dependency was not found. Please install it with `pip install optuna` (or requirements.txt)."
            )

        optimizer_enabled = bool(setup_args.get("optimizer_enabled"))
        if not optimizer_enabled:
            raise ValueError("CampaignRunner only runs when optimizer_enabled=true")

        max_runs = self._safe_int(setup_args.get("optimizer_max_runs"), default=0)
        if max_runs < 1:
            raise ValueError("optimizer_max_runs must be at least 1")

        seed = self._safe_int(setup_args.get("optimizer_seed"), default=42)
        max_attempts = max(max_runs * 5, max_runs + 10)
        optimizer_root_raw = str(setup_args.get("optimizer_artifact_root") or "").strip()
        optimizer_root = (
            Path(optimizer_root_raw).expanduser().resolve()
            if optimizer_root_raw
            else self.optimizer_root
        )
        optimizer_root.mkdir(parents=True, exist_ok=True)

        campaign_id = self._campaign_id()
        campaign_dir = optimizer_root / campaign_id
        campaign_dir.mkdir(parents=True, exist_ok=True)
        runs_path = campaign_dir / "runs.jsonl"

        base_setup = dict(setup_args)
        base_setup["optimizer_enabled"] = True
        base_setup["shap_enabled"] = False
        universe_raw = base_setup.get("feature_columns")
        if not isinstance(universe_raw, (list, tuple)):
            raise ValueError("feature_columns is required for the optimizer and must be a list/tuple")
        feature_universe = [str(x).strip() for x in universe_raw if str(x).strip()]
        if not feature_universe:
            raise ValueError("feature_columns must not be empty for the optimizer")
        base_setup["feature_columns"] = list(feature_universe)

        study = optuna.create_study(
            directions=["maximize", "maximize", "maximize"],
            sampler=optuna.samplers.NSGAIISampler(seed=seed),
        )

        run_records: List[Dict[str, Any]] = []
        successful_runs = 0
        failed_runs = 0
        attempts = 0

        while successful_runs < max_runs and attempts < max_attempts:
            attempts += 1
            trial = study.ask()
            trial_told = False
            selection = suggest_subgroup_config(trial, feature_universe=feature_universe)
            selection_summary = summarize_selection(selection, feature_universe=feature_universe)
            excluded_features = build_excluded_features(selection, feature_universe=feature_universe)
            active_feature_count = len([c for c in feature_universe if c not in set(excluded_features)])

            trial.set_user_attr("excluded_features", excluded_features)
            trial.set_user_attr("subgroup_timeframe_modes", selection_summary["subgroup_timeframe_modes"])
            trial.set_user_attr("included_subgroups", selection_summary["included_subgroups"])
            trial.set_user_attr("excluded_subgroups", selection_summary["excluded_subgroups"])

            run_setup = dict(base_setup)
            run_setup["model_name"] = None
            run_setup["ablation_exclude_features"] = excluded_features

            started = self._utc_now()
            started_utc = started.strftime("%Y-%m-%dT%H:%M:%SZ")

            run_payload: Dict[str, Any] = {
                "campaign_id": campaign_id,
                "run_index": int(attempts),
                "trial_id": int(trial.number),
                "status": "failed",
                "started_utc": started_utc,
                "finished_utc": started_utc,
                "duration_sec": 0.0,
                "model_id": None,
                "artifact_dir": None,
                "included_subgroups": list(selection_summary["included_subgroups"]),
                "excluded_subgroups": list(selection_summary["excluded_subgroups"]),
                "subgroup_timeframe_modes": dict(selection_summary["subgroup_timeframe_modes"]),
                "excluded_features": list(excluded_features),
                "params": dict(trial.params),
                "active_feature_count": int(active_feature_count),
                "active_feature_count_by_tf": feature_count_by_timeframe(
                    excluded_features,
                    feature_universe=feature_universe,
                ),
                "baseline_mean_net_bps_all": 0.0,
                "baseline_worst_fold_mean_net_bps_all": float("-inf"),
                "baseline_top1_mean_net_bps_all": 0.0,
                "baseline_p1_5_mean_net_bps_all": 0.0,
                "baseline_trade_count": 0,
                "baseline_trade_rate": 0.0,
                "baseline_hit_rate": 0.0,
                "baseline_mean_net_bps_trade": 0.0,
                "gate_passed": False,
                "gate_fail_reasons": [],
                "rank_score": 0.0,
                "error": None,
                "failure_reason": None,
            }

            try:
                result = await self.training_runner.run(run_setup)
                decision_baseline = result.get("decision_baseline", {}) if isinstance(result, dict) else {}
                model_id = result.get("model_id") if isinstance(result, dict) else None
                artifact_dir = result.get("artifact_dir") if isinstance(result, dict) else None

                mean_all = self._safe_float(decision_baseline.get("mean_net_bps_all"), 0.0)
                worst_fold = self._safe_float(decision_baseline.get("worst_fold_mean_net_bps_all"), float("-inf"))
                trade_count = self._safe_int(decision_baseline.get("trade_count"), 0)
                objective_values = [float(mean_all), float(worst_fold), float(trade_count)]

                # Write the attrs before the trial is COMPLETE.
                trial.set_user_attr("model_id", model_id)
                trial.set_user_attr("artifact_dir", artifact_dir)
                study.tell(trial, objective_values)
                trial_told = True

                successful_runs += 1

                run_payload["status"] = "success"
                run_payload["model_id"] = model_id
                run_payload["artifact_dir"] = artifact_dir
                run_payload["baseline_mean_net_bps_all"] = mean_all
                run_payload["baseline_worst_fold_mean_net_bps_all"] = worst_fold
                run_payload["baseline_top1_mean_net_bps_all"] = self._safe_float(
                    decision_baseline.get("top1_mean_net_bps_all"), 0.0
                )
                run_payload["baseline_p1_5_mean_net_bps_all"] = self._safe_float(
                    decision_baseline.get("p1_5_mean_net_bps_all"), 0.0
                )
                run_payload["baseline_trade_count"] = trade_count
                run_payload["baseline_trade_rate"] = self._safe_float(decision_baseline.get("trade_rate"), 0.0)
                run_payload["baseline_hit_rate"] = self._safe_float(decision_baseline.get("hit_rate"), 0.0)
                run_payload["baseline_mean_net_bps_trade"] = self._safe_float(
                    decision_baseline.get("mean_net_bps_trade"), 0.0
                )
                run_payload["gate_passed"] = bool(decision_baseline.get("gate_passed", False))
                run_payload["gate_fail_reasons"] = list(decision_baseline.get("gate_fail_reasons", []))
                run_payload["overall_metrics"] = dict(result.get("overall_metrics") or {})
                run_payload["selection_status"] = result.get("selection_status")
                run_payload["selection_passed"] = bool(result.get("selection_passed", False))
                run_payload["selection_fail_reasons"] = list(result.get("selection_fail_reasons", []))
                run_payload["error"] = None
                run_payload["failure_reason"] = None
            except Exception as exc:
                failed_runs += 1
                if not trial_told:
                    try:
                        study.tell(trial, state=TrialState.FAIL)
                        trial_told = True
                    except Exception as tell_exc:
                        # Do not fail the campaign: log it if the trial is already complete or the state transition fails.
                        self.logger.warning(
                            "Could not set the optimizer trial FAIL state - "
                            f"trial_id={trial.number}, error={tell_exc}"
                        )
                run_payload["status"] = "failed"
                run_payload["error"] = str(exc)
                safe_reason = self._safe_trial_failure_reason(exc)
                run_payload["failure_reason"] = safe_reason
                await self._emit_trial_event(
                    event_type="optimizer_trial_failed",
                    message=f"Trial {int(trial.number)} failed: {safe_reason}",
                    progress_pct=52,
                )

            finished = self._utc_now()
            run_payload["finished_utc"] = finished.strftime("%Y-%m-%dT%H:%M:%SZ")
            run_payload["duration_sec"] = float((finished - started).total_seconds())

            append_jsonl(runs_path, run_payload)
            run_records.append(run_payload)

            self.logger.info(
                "Optimizer run completed - "
                f"campaign_id={campaign_id}, run_index={attempts}, status={run_payload['status']}, "
                f"successful_runs={successful_runs}/{max_runs}, failed_runs={failed_runs}"
            )

        pareto_front: List[Dict[str, Any]] = []
        for best_trial in study.best_trials:
            attrs = best_trial.user_attrs or {}
            pareto_front.append(
                {
                    "trial_id": int(best_trial.number),
                    "values": list(best_trial.values or []),
                    "model_id": attrs.get("model_id"),
                    "artifact_dir": attrs.get("artifact_dir"),
                    "included_subgroups": attrs.get("included_subgroups", []),
                    "excluded_subgroups": attrs.get("excluded_subgroups", []),
                    "subgroup_timeframe_modes": attrs.get("subgroup_timeframe_modes", {}),
                    "excluded_features": attrs.get("excluded_features", []),
                }
            )

        campaign_config = {
            "campaign_id": campaign_id,
            "created_utc": self._utc_now_str(),
            "optimizer": {
                "name": "optuna_nsga2",
                "seed": int(seed),
                "max_runs": int(max_runs),
                "max_attempts": int(max_attempts),
                "directions": ["maximize", "maximize", "maximize"],
            },
            "decision_policy": {
                "selection_source": "decision_baseline_run_config_policy",
                "notes": "Gate/ranking is computed from decision_baseline metrics only.",
            },
            "gate": {
                "baseline_mean_net_bps_all_gt": 0.05,
                "baseline_worst_fold_mean_net_bps_all_ge": -1.0,
                "baseline_trade_count_ge": "dynamic(max(200, sample_count*0.003))",
                "baseline_trade_rate_ge": 0.006,
                "baseline_trade_rate_le": 0.2,
                "baseline_oof_coverage_ge": 0.55,
                "source": "model_selection (training runner)",
            },
            "ranking": {
                "formula": "0.50*norm(mean_net_all) + 0.25*norm(worst_fold) + 0.15*norm(p1_5) + 0.10*norm(log1p(trade_count))"
            },
            "base_setup": {
                k: v
                for k, v in base_setup.items()
                if k not in {"ablation_exclude_features"}
            },
        }

        objective_names = ["mean_net_bps_all", "worst_fold_mean_net_bps_all", "trade_count"]
        optimization_history = build_optimization_history(run_records, objective_key="baseline_mean_net_bps_all")
        param_importance = build_param_importance(study, objective_names)

        outputs = finalize_campaign_outputs(
            campaign_dir=campaign_dir,
            campaign_config=campaign_config,
            run_records=run_records,
            pareto_front=pareto_front,
            optimization_history=optimization_history,
            param_importance=param_importance,
            objective_names=objective_names,
        )
        selected_model = outputs.get("selected_model")
        if not isinstance(selected_model, dict):
            raise RuntimeError("Optimizer campaign completed but there is no successful trial")
        selected_artifact_dir = str(selected_model.get("artifact_dir") or "").strip()
        selected_model_id = str(selected_model.get("model_id") or "").strip()
        if not selected_artifact_dir or not selected_model_id:
            raise RuntimeError("Optimizer selected model artifact_dir/model_id must not be empty")

        selected_decision_baseline = {
            "thresholds": {
                "buffer_bps": self._safe_float(setup_args.get("buffer_bps"), 0.0),
                "min_edge_score": self._safe_float(setup_args.get("min_edge_score"), 0.0),
                "unc_floor_bps": self._safe_float(setup_args.get("unc_floor_bps"), 0.0),
            },
            "trade_count": self._safe_int(selected_model.get("baseline_trade_count"), 0),
            "trade_rate": self._safe_float(selected_model.get("baseline_trade_rate"), 0.0),
            "mean_net_bps_all": self._safe_float(selected_model.get("baseline_mean_net_bps_all"), 0.0),
            "mean_net_bps_trade": self._safe_float(selected_model.get("baseline_mean_net_bps_trade"), 0.0),
            "hit_rate": self._safe_float(selected_model.get("baseline_hit_rate"), 0.0),
            "top1_mean_net_bps_all": self._safe_float(selected_model.get("baseline_top1_mean_net_bps_all"), 0.0),
            "p1_5_mean_net_bps_all": self._safe_float(selected_model.get("baseline_p1_5_mean_net_bps_all"), 0.0),
            "worst_fold_mean_net_bps_all": self._safe_float(
                selected_model.get("baseline_worst_fold_mean_net_bps_all"),
                float("-inf"),
            ),
            "gate_passed": bool(selected_model.get("gate_passed", False)),
            "gate_fail_reasons": list(selected_model.get("gate_fail_reasons", [])),
        }

        if successful_runs < max_runs:
            self.logger.warning(
                "Optimizer campaign hit the max_attempts limit - "
                f"campaign_id={campaign_id}, successful_runs={successful_runs}, max_runs={max_runs}"
            )

        return {
            "campaign_id": campaign_id,
            "campaign_dir": str(campaign_dir),
            "optimizer_artifact_root": str(optimizer_root),
            "requested_runs": int(max_runs),
            "attempted_runs": int(attempts),
            "successful_runs": int(successful_runs),
            "failed_runs": int(failed_runs),
            "model_id": selected_model_id,
            "artifact_dir": selected_artifact_dir,
            "gate_passed": bool(selected_model.get("gate_passed", False)),
            "gate_fail_reasons": list(selected_model.get("gate_fail_reasons", [])),
            "decision_baseline": selected_decision_baseline,
            "overall_metrics": dict(selected_model.get("overall_metrics") or {}),
            "selection_status": selected_model.get("selection_status"),
            "selection_passed": bool(selected_model.get("selection_passed", False)),
            "selection_fail_reasons": list(selected_model.get("selection_fail_reasons", [])),
            "selected_model": dict(selected_model),
            "best_model_count": int(len(outputs.get("best_models", []))),
            "best_models_file": str(campaign_dir / "best_models.json"),
            "runs_file": str(campaign_dir / "runs.jsonl"),
            "summary_file": str(campaign_dir / "summary.json"),
            "pareto_file": str(campaign_dir / "pareto_front.json"),
            "timeframe_report_file": str(campaign_dir / "timeframe_subgroup_report.json"),
            "best_models_preview": [
                {
                    "rank": row.get("rank"),
                    "model_id": row.get("model_id"),
                    "rank_score": row.get("rank_score"),
                    "baseline_mean_net_bps_all": row.get("baseline_mean_net_bps_all"),
                    "baseline_worst_fold_mean_net_bps_all": row.get("baseline_worst_fold_mean_net_bps_all"),
                    "baseline_trade_count": row.get("baseline_trade_count"),
                }
                for row in outputs.get("best_models", [])[:10]
            ],
        }
