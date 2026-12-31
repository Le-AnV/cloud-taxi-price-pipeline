"""S3 model registry publisher validating manifest.json against contract schema."""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import joblib

from taxi_features.schema import FEATURE_CONTRACT_VERSION

SCHEMA_PATH = (
    Path(__file__).resolve().parents[2]
    / "contracts"
    / "ml"
    / "model_manifest.schema.json"
)


def export_serving_payload(
    artifact: Any,
    *,
    model_name: str,
    model_version: str,
    target_name: str = "fare_amount",
) -> dict[str, Any]:
    """Extract a self-contained dict with zero taxi_ml class references."""
    if isinstance(artifact, dict) and artifact.get("artifact_format") == (
        "taxi_fare_serving_v1"
    ):
        return {
            **artifact,
            "model_name": model_name,
            "model_version": model_version,
            "target_name": target_name,
        }
    return {
        "artifact_format": "taxi_fare_serving_v1",
        "model_name": model_name,
        "model_version": model_version,
        "target_name": target_name,
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_columns": list(artifact.feature_columns),
        "preprocessor": artifact.preprocessor,
        "model": artifact.model,
        "use_log1p": bool(artifact.use_log1p),
        "smearing_factor": float(artifact.smearing_factor),
        "min_fare": float(artifact.min_fare),
    }


def export_quantile_serving_payload(
    bundle: Any,
    *,
    model_name: str,
    model_version: str,
    target_name: str = "fare_amount",
    confidence_level: float = 0.80,
) -> dict[str, Any]:
    """Extract a self-contained CQR quantile dict with zero taxi_ml class refs."""
    if isinstance(bundle, dict) and bundle.get("artifact_format") == (
        "taxi_quantile_serving_v1"
    ):
        return {
            **bundle,
            "model_name": model_name,
            "model_version": model_version,
            "target_name": target_name,
            "confidence_level": float(confidence_level),
        }
    return {
        "artifact_format": "taxi_quantile_serving_v1",
        "model_name": model_name,
        "model_version": model_version,
        "target_name": target_name,
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_columns": list(bundle.feature_columns),
        "preprocessor": bundle.preprocessor,
        "model_p10": bundle.model_p10,
        "model_p50": bundle.model_p50,
        "model_p90": bundle.model_p90,
        "q_hat": float(bundle.q_hat),
        "min_fare": float(bundle.min_fare),
        "confidence_level": float(confidence_level),
    }


def build_and_validate_manifest(
    report: dict[str, Any],
    *,
    model_name: str,
    model_version: str,
    artifact_uri: str,
    scikit_learn_version: str = "1.6.1",
    trained_at: str | None = None,
    schema_path: Path = SCHEMA_PATH,
) -> dict[str, Any]:
    """Build manifest.json and validate it strictly against Draft 2020-12 schema."""
    champion = str(report["champion_model"])
    test_metrics = report["models"][champion]["test_clean"]
    manifest: dict[str, Any] = {
        "model_name": model_name,
        "model_version": model_version,
        "artifact_uri": artifact_uri,
        "feature_contract_version": str(
            report.get("feature_contract_version", FEATURE_CONTRACT_VERSION)
        ),
        "iceberg_snapshot_id": str(report.get("mart_iceberg_snapshot_id", "unknown")),
        "trained_at": trained_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scikit_learn_version": scikit_learn_version,
        "metrics": {
            "rmse": float(test_metrics["rmse"]),
            "mae": float(test_metrics["mae"]),
            "r2": float(test_metrics["r2"]),
        },
    }
    mlflow_run_id = report.get("mlflow_run_id")
    if mlflow_run_id:
        manifest["mlflow_run_id"] = str(mlflow_run_id)

    import jsonschema

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(manifest)
    return manifest


def _download_s3_file(s3_uri: str, target: Path) -> None:
    import boto3

    parsed = urlparse(s3_uri)
    boto3.client("s3").download_file(
        parsed.netloc, parsed.path.lstrip("/"), str(target)
    )


def _upload_s3_file(local_path: Path, s3_uri: str, content_type: str) -> None:
    import boto3

    parsed = urlparse(s3_uri)
    boto3.client("s3").upload_file(
        str(local_path),
        parsed.netloc,
        parsed.path.lstrip("/"),
        ExtraArgs={
            "ServerSideEncryption": "AES256",
            "ContentType": content_type,
        },
    )


def publish_quantiles_artifact(
    benchmark_dir: str,
    registry_uri: str,
    *,
    model_version: str = "v1",
    model_name: str = "nyc-taxi-fare-cqr",
    quantiles_filename: str = "quantile_models.joblib",
    target_name: str = "fare_amount",
    confidence_level: float = 0.80,
) -> str:
    """Export self-contained CQR quantiles.joblib without touching manifest/model."""
    bench_str = benchmark_dir.rstrip("/")
    reg_str = registry_uri.rstrip("/")
    version_prefix = f"{reg_str}/{model_version}"

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        if bench_str.startswith("s3://"):
            quantiles_in = work / quantiles_filename
            _download_s3_file(f"{bench_str}/{quantiles_filename}", quantiles_in)
        else:
            quantiles_in = Path(bench_str) / quantiles_filename

        bundle = joblib.load(quantiles_in)
        payload = export_quantile_serving_payload(
            bundle,
            model_name=model_name,
            model_version=model_version,
            target_name=target_name,
            confidence_level=confidence_level,
        )

        if reg_str.startswith("s3://"):
            quantiles_out = work / "quantiles.joblib"
            joblib.dump(payload, quantiles_out)
            dest_uri = f"{version_prefix}/quantiles.joblib"
            _upload_s3_file(quantiles_out, dest_uri, "application/octet-stream")
            return dest_uri

        out_dir = Path(version_prefix)
        out_dir.mkdir(parents=True, exist_ok=True)
        dest_path = out_dir / "quantiles.joblib"
        joblib.dump(payload, dest_path)
        return str(dest_path)


def publish_model_version(
    benchmark_dir: str,
    registry_uri: str,
    *,
    model_version: str = "v1",
    model_name: str = "nyc-taxi-fare-lgbm",
    scikit_learn_version: str = "1.6.1",
    report_filename: str = "benchmark_report.json",
    artifact_filename: str = "champion_model.joblib",
    target_name: str = "fare_amount",
    quantiles_filename: str | None = None,
    confidence_level: float = 0.80,
) -> dict[str, Any]:
    """Export serving payload + validated manifest.json to local or S3 registry."""
    bench_str = benchmark_dir.rstrip("/")
    reg_str = registry_uri.rstrip("/")
    version_prefix = f"{reg_str}/{model_version}"
    artifact_uri = (
        f"{version_prefix}/model.joblib"
        if reg_str.startswith("s3://")
        else f"s3://local-registry/models/fare/{model_version}/model.joblib"
    )

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        if bench_str.startswith("s3://"):
            report_in = work / report_filename
            champ_in = work / artifact_filename
            _download_s3_file(f"{bench_str}/{report_filename}", report_in)
            _download_s3_file(f"{bench_str}/{artifact_filename}", champ_in)
        else:
            report_in = Path(bench_str) / report_filename
            champ_in = Path(bench_str) / artifact_filename

        report = json.loads(report_in.read_text(encoding="utf-8"))
        champion_art = joblib.load(champ_in)
        serving_payload = export_serving_payload(
            champion_art,
            model_name=model_name,
            model_version=model_version,
            target_name=target_name,
        )
        manifest = build_and_validate_manifest(
            report,
            model_name=model_name,
            model_version=model_version,
            artifact_uri=artifact_uri,
            scikit_learn_version=scikit_learn_version,
        )

        if reg_str.startswith("s3://"):
            model_out = work / "model.joblib"
            manifest_out = work / "manifest.json"
            joblib.dump(serving_payload, model_out)
            manifest_out.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            _upload_s3_file(
                model_out, f"{version_prefix}/model.joblib", "application/octet-stream"
            )
            _upload_s3_file(
                manifest_out, f"{version_prefix}/manifest.json", "application/json"
            )
        else:
            out_dir = Path(version_prefix)
            out_dir.mkdir(parents=True, exist_ok=True)
            joblib.dump(serving_payload, out_dir / "model.joblib")
            (out_dir / "manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    if quantiles_filename:
        publish_quantiles_artifact(
            benchmark_dir=bench_str,
            registry_uri=reg_str,
            model_version=model_version,
            model_name=f"{model_name}-cqr",
            quantiles_filename=quantiles_filename,
            target_name=target_name,
            confidence_level=confidence_level,
        )

    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Publish champion model and validated manifest.json to registry."
    )
    parser.add_argument("--benchmark-dir", required=True)
    parser.add_argument("--registry-uri", required=True)
    parser.add_argument("--model-version", default="v1")
    parser.add_argument("--model-name", default="nyc-taxi-fare-lgbm")
    parser.add_argument("--scikit-learn-version", default="1.6.1")
    parser.add_argument("--report-filename", default="benchmark_report.json")
    parser.add_argument("--artifact-filename", default="champion_model.joblib")
    parser.add_argument("--target-name", default="fare_amount")
    parser.add_argument("--quantiles-filename", default=None)
    parser.add_argument("--confidence-level", type=float, default=0.80)
    parser.add_argument("--quantiles-only", action="store_true")
    args = parser.parse_args(argv)

    if args.quantiles_only:
        if not args.quantiles_filename:
            parser.error("--quantiles-filename is required with --quantiles-only")
        dest = publish_quantiles_artifact(
            benchmark_dir=args.benchmark_dir,
            registry_uri=args.registry_uri,
            model_version=args.model_version,
            model_name=args.model_name,
            quantiles_filename=args.quantiles_filename,
            target_name=args.target_name,
            confidence_level=args.confidence_level,
        )
        print(json.dumps({"quantiles_uri": dest}, indent=2))
        return

    manifest = publish_model_version(
        benchmark_dir=args.benchmark_dir,
        registry_uri=args.registry_uri,
        model_version=args.model_version,
        model_name=args.model_name,
        scikit_learn_version=args.scikit_learn_version,
        report_filename=args.report_filename,
        artifact_filename=args.artifact_filename,
        target_name=args.target_name,
        quantiles_filename=args.quantiles_filename,
        confidence_level=args.confidence_level,
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
