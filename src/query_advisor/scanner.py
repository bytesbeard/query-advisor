"""Scanner for identifying slow queries in BigQuery INFORMATION_SCHEMA."""

from typing import List, Dict, Any

from google.cloud import bigquery


class SlowQueryScanner:
    """Scans BigQuery INFORMATION_SCHEMA for queries exceeding duration thresholds."""

    def __init__(self, project_id: str):
        """Initialize scanner with project ID.
        
        Args:
            project_id: Google Cloud project ID to scan.
        """
        self.project_id = project_id
        self.client = bigquery.Client(project=project_id)

    def scan(
        self,
        threshold_seconds: int = 60,
        limit: int = 20,
        days_back: int = 7,
    ) -> List[Dict[str, Any]]:
        """Scan for queries exceeding the duration threshold.
        
        Args:
            threshold_seconds: Minimum query duration to include.
            limit: Maximum number of results to return.
            days_back: Number of days to look back.
            
        Returns:
            List of query metadata dictionaries.
        """
        query = f"""
        SELECT
            job_id,
            user_email,
            query,
            creation_time,
            end_time,
            TIMESTAMP_DIFF(end_time, start_time, SECOND) as duration_seconds,
            total_bytes_processed,
            total_slot_ms / 1000 / 3600 as slot_hours,
            cache_hit,
            statement_type
        FROM
            `{self.project_id}.region-us.INFORMATION_SCHEMA.JOBS_BY_PROJECT`
        WHERE
            creation_time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days_back} DAY)
            AND job_type = 'QUERY'
            AND state = 'DONE'
            AND error_result IS NULL
            AND TIMESTAMP_DIFF(end_time, start_time, SECOND) > {threshold_seconds}
        ORDER BY
            duration_seconds DESC
        LIMIT {limit}
        """

        results = self.client.query(query).result()
        
        return [
            {
                "job_id": row.job_id,
                "user_email": row.user_email,
                "query_text": row.query,
                "creation_time": row.creation_time,
                "end_time": row.end_time,
                "duration_seconds": row.duration_seconds,
                "bytes_processed": row.total_bytes_processed or 0,
                "slot_hours": row.slot_hours or 0,
                "cache_hit": row.cache_hit,
                "statement_type": row.statement_type,
            }
            for row in results
        ]

    def get_query_stages(self, job_id: str) -> List[Dict[str, Any]]:
        """Get execution stages for a specific job.
        
        Args:
            job_id: BigQuery job ID.
            
        Returns:
            List of stage execution details.
        """
        job = self.client.get_job(job_id)
        
        if not job.query_plan:
            return []

        return [
            {
                "name": stage.name,
                "status": stage.status,
                "slot_ms": stage.slot_ms,
                "records_read": stage.records_read,
                "records_written": stage.records_written,
                "shuffle_output_bytes": stage.shuffle_output_bytes,
                "wait_ratio_avg": stage.wait_ratio_avg,
                "read_ratio_avg": stage.read_ratio_avg,
                "compute_ratio_avg": stage.compute_ratio_avg,
                "write_ratio_avg": stage.write_ratio_avg,
            }
            for stage in job.query_plan
        ]
