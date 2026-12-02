S = 9152

import argparse
import json

PRICING_DATE = "2026-12-02"

USD_INR = 90.0
HOURS = 730
DAYS = 30
RECORDS_PER_CART_PER_DAY = 86400 // 10

UNIT_PRICES_USD = {
    "rds_postgres_m6g_large_multi_az_hour": 0.356,
    "rds_postgres_t4g_medium_single_az_hour": 0.084,
    "rds_gp3_gb_month_single_az": 0.131,
    "rds_gp3_gb_month_multi_az": 0.262,
    "fargate_vcpu_hour": 0.0426,
    "fargate_gb_hour": 0.00467,
    "alb_hour": 0.0239,
    "alb_lcu_hour": 0.008,
    "s3_standard_gb_month": 0.025,
    "cloudwatch_logs_and_metrics_month_small": 15.0,
    "cloudwatch_logs_and_metrics_month_large": 40.0,
    "backup_storage_gb_month": 0.119,
}


def scenario(carts, pg_bytes_per_row, hot_days, parquet_bytes_per_row):
    p = UNIT_PRICES_USD
    rows_per_day = carts * RECORDS_PER_CART_PER_DAY
    hot_gb = rows_per_day * hot_days * pg_bytes_per_row / 1e9
    year_rows = rows_per_day * 365
    archive_gb = year_rows * parquet_bytes_per_row / 1e9
    large = carts >= 1000

    if large:
        db_hours = p["rds_postgres_m6g_large_multi_az_hour"] * HOURS
        storage_gb = max(100, hot_gb * 1.5)
        storage = storage_gb * p["rds_gp3_gb_month_multi_az"]
        app = 2 * (1.0 * p["fargate_vcpu_hour"] + 2.0 * p["fargate_gb_hour"]) * HOURS
        alb = (p["alb_hour"] + 1.0 * p["alb_lcu_hour"]) * HOURS
        logs = p["cloudwatch_logs_and_metrics_month_large"]
        backup = max(0.0, storage_gb * 0.5) * p["backup_storage_gb_month"]
    else:
        db_hours = p["rds_postgres_t4g_medium_single_az_hour"] * HOURS
        storage_gb = max(20, hot_gb * 1.5)
        storage = storage_gb * p["rds_gp3_gb_month_single_az"]
        app = 1 * (0.5 * p["fargate_vcpu_hour"] + 1.0 * p["fargate_gb_hour"]) * HOURS
        alb = (p["alb_hour"] + 0.25 * p["alb_lcu_hour"]) * HOURS
        logs = p["cloudwatch_logs_and_metrics_month_small"]
        backup = 0.0
    s3 = archive_gb * p["s3_standard_gb_month"]

    lines = {
        "PostgreSQL instance": db_hours,
        "PostgreSQL storage (hot window)": storage,
        "Application containers": app,
        "Load balancer": alb,
        "Logs and metrics": logs,
        "Backups beyond free allowance": backup,
        "S3 archive (1 year, Parquet)": s3,
    }
    total_usd = sum(lines.values())
    total_inr = total_usd * USD_INR
    return {
        "carts": carts,
        "rows_per_day": rows_per_day,
        "hot_window_days": hot_days,
        "hot_gb": round(hot_gb, 1),
        "provisioned_db_storage_gb": round(storage_gb, 1),
        "archive_gb_after_one_year": round(archive_gb, 1),
        "lines_usd": {k: round(v, 2) for k, v in lines.items()},
        "total_usd_per_month": round(total_usd, 2),
        "total_inr_per_month": round(total_inr),
        "inr_per_cart_per_month": round(total_inr / carts, 2),
    }


def main():
    global USD_INR
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg-bytes-per-row", type=float, default=230.0)
    parser.add_argument("--parquet-bytes-per-row", type=float, default=20.0)
    parser.add_argument("--hot-days", type=int, default=30)
    parser.add_argument("--usd-inr", type=float, default=USD_INR)
    args = parser.parse_args()
    USD_INR = args.usd_inr

    out = {
        "S": S,
        "pricing_date": PRICING_DATE,
        "status": "UNVERIFIED ESTIMATE: unit prices are not read from the AWS price list",
        "usd_inr": USD_INR,
        "unit_prices_usd": UNIT_PRICES_USD,
        "scenarios": [scenario(c, args.pg_bytes_per_row, args.hot_days, args.parquet_bytes_per_row)
                      for c in (100, 2000)],
        "target_inr_per_cart_per_month_excluding_sim": 60,
    }
    big = out["scenarios"][1]
    out["meets_target_at_2000"] = big["inr_per_cart_per_month"] <= 60
    drivers = sorted(big["lines_usd"].items(), key=lambda kv: kv[1], reverse=True)[:3]
    out["top_three_cost_drivers_at_2000"] = [{"item": k, "usd": v, "share_pct": round(v / big["total_usd_per_month"] * 100, 1)}
                                              for k, v in drivers]
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
