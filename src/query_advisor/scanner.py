"""BigQuery INFORMATION_SCHEMA scanner for slow queries."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from google.cloud import bigquery
from google.api_core import exceptions as gcp_exceptions


@dataclass
class QueryInfo:
    """Information about a slow query."""
    job_id: str
    project_id: str
    user_email: str
    query_text: str
    start_time: datetime
    end_time: datetime
    total_bytes_processed: int
    total_slot_ms: int
    duration_seconds: float
    cache_hit: bool
    error_result: Optional[str] = None
    
    @property
    def duration_formatted(self) -> str:
        """Return human-readable duration."""
        if self.duration_seconds < 60:
            return f"{self.duration_seconds:.1f}s"
        elif self.duration_seconds < 3600:
            minutes = self.duration_seconds / 60
            return f"{minutes:.1f}m"
        else:
            hours = self.duration_seconds / 3600
            return f"{hours:.1f}h"
    
    @property
    def bytes_processed_formatted(self) -> str:
        """Return human-readable bytes processed."""
        bytes_val = self.total_bytes_processed
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if bytes_val < 1024:
                return f"{bytes_val:.1f} {unit}"
            bytes_val /= 1024
        return f"{bytes_val:.1f} PB"


class SlowQueryScanner:
    """Scans BigQuery INFORMATION_SCHEMA for slow queries."""
    
    def __init__(
        self,
        project_id: str,
        duration_threshold_seconds: float = 30.0,
        lookback_hours: int = 24,
        region: str = "us"
    ):
        self.project_id = project_id
        self.duration_threshold_seconds = duration_threshold_seconds
        self.lookback_hours = lookback_hours
        self.region = region
        self.client = bigquery.Client(project=project_id)
    
    def scan(self, limit: int = 100) -> list[QueryInfo]:
        """Scan for slow queries in the configured time window."""
        query = f"""
        SELECT
            job_id,
            project_id,
            user_email,
            query,
            start_time,
            end_time,
            total_bytes_processed,
            total_slot_ms,
            TIMESTAMP_DIFF(end_time, start_time, SECOND) as duration_seconds,
            cache_hit,
            error_result
        FROM
            `{self.project_id}.region-{self.region}.INFORMATION_SCHEMA.JOBS`
        WHERE
            job_type = 'QUERY'
            AND state = 'DONE'
            AND creation_time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {self.lookback_hours} HOUR)
            AND TIMESTAMP_DIFF(end_time, start_time, SECOND) > {self.duration_threshold_seconds}
            AND query IS NOT NULL
            AND start_time IS NOT NULL
            AND end_time IS NOT NULL
        ORDER BY
            duration_seconds DESC
        LIMIT {limit}
        """
        
        try:
            results = self.client.query(query).result()
        except gcp_exceptions.NotFound as e:
            raise ValueError(
                f"Could not access INFORMATION_SCHEMA for project '{self.project_id}' "
                f"in region '{self.region}'. Verify the project and region are correct."
            ) from e
        except gcp_exceptions.PermissionDenied as e:
            raise PermissionError(
                f"Permission denied accessing INFORMATION_SCHEMA. "
                f"Ensure you have 'bigquery.jobs.list' permission on project '{self.project_id}'."
            ) from e
        
        queries = []
        for row in results:
            # Skip rows with missing critical data
            if row.start_time is None or row.end_time is None:
                continue
            
            # Handle potentially missing statistics
            total_bytes = row.total_bytes_processed
            if total_bytes is None:
                total_bytes = 0
            
            total_slot_ms = row.total_slot_ms
            if total_slot_ms is None:
                total_slot_ms = 0
            
            duration = row.duration_seconds
            if duration is None:
                # Calculate from timestamps if not provided
                duration = (row.end_time - row.start_time).total_seconds()
            
            cache_hit = row.cache_hit
            if cache_hit is None:
                cache_hit = False
            
            error_result = None
            if row.error_result is not None:
                try:
                    error_result = str(row.error_result)
                except Exception:
                    error_result = "Unknown error"
            
            query_info = QueryInfo(
                job_id=row.job_id,
                project_id=row.project_id or self.project_id,
                user_email=row.user_email or "unknown",
                query_text=row.query or "",
                start_time=row.start_time,
                end_time=row.end_time,
                total_bytes_processed=total_bytes,
                total_slot_ms=total_slot_ms,
                duration_seconds=float(duration),
                cache_hit=cache_hit,
                error_result=error_result
            )
            queries.append(query_info)
        
        return queries
    
    def get_query_by_job_id(self, job_id: str) -> Optional[QueryInfo]:
        """Retrieve a specific query by its job ID."""
        query = f"""
        SELECT
            job_id,
            project_id,
            user_email,
            query,
            start_time,
            end_time,
            total_bytes_processed,
            total_slot_ms,
            TIMESTAMP_DIFF(end_time, start_time, SECOND) as duration_seconds,
            cache_hit,
            error_result
        FROM
            `{self.project_id}.region-{self.region}.INFORMATION_SCHEMA.JOBS`
        WHERE
            job_id = @job_id
        LIMIT 1
        """
        
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("job_id", "STRING", job_id)
            ]
        )
        
        try:
            results = self.client.query(query, job_config=job_config).result()
        except gcp_exceptions.NotFound:
            return None
        except gcp_exceptions.PermissionDenied:
            return None
        
        for row in results:
            # Handle missing timestamps
            if row.start_time is None or row.end_time is None:
                return None
            
            total_bytes = row.total_bytes_processed or 0
            total_slot_ms = row.total_slot_ms or 0
            duration = row.duration_seconds
            if duration is None:
                duration = (row.end_time - row.start_time).total_seconds()
            
            return QueryInfo(
                job_id=row.job_id,
                project_id=row.project_id or self.project_id,
                user_email=row.user_email or "unknown",
                query_text=row.query or "",
                start_time=row.start_time,
                end_time=row.end_time,
                total_bytes_processed=total_bytes,
                total_slot_ms=total_slot_ms,
                duration_seconds=float(duration),
                cache_hit=row.cache_hit or False,
                error_result=str(row.error_result) if row.error_result else None
            )
        
        return None
