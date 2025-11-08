"""BigQuery INFORMATION_SCHEMA scanner for slow queries."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from google.cloud import bigquery
from google.api_core import exceptions as gcp_exceptions


@dataclass
class QueryInfo:
    """Information about a BigQuery job."""
    job_id: str
    query: str
    user_email: str
    start_time: datetime
    end_time: datetime
    total_bytes_processed: int
    total_slot_ms: int
    duration_seconds: float
    project_id: str
    referenced_tables: list[str]
    error_message: Optional[str] = None
    cache_hit: bool = False
    total_bytes_billed: int = 0


class QueryScannerError(Exception):
    """Custom exception for scanner errors."""
    pass


class QueryScanner:
    """Scans BigQuery INFORMATION_SCHEMA for slow queries."""
    
    def __init__(
        self,
        project_id: str,
        region: str = "us",
        duration_threshold_seconds: float = 30.0,
        lookback_hours: int = 24,
    ):
        """Initialize the scanner.
        
        Args:
            project_id: GCP project ID to scan
            region: BigQuery region (default: us)
            duration_threshold_seconds: Minimum query duration to include
            lookback_hours: How far back to scan for queries
        """
        self.project_id = project_id
        self.region = region
        self.duration_threshold_seconds = duration_threshold_seconds
        self.lookback_hours = lookback_hours
        self._client: Optional[bigquery.Client] = None
    
    @property
    def client(self) -> bigquery.Client:
        """Lazy initialization of BigQuery client."""
        if self._client is None:
            try:
                self._client = bigquery.Client(project=self.project_id)
            except Exception as e:
                raise QueryScannerError(f"Failed to initialize BigQuery client: {e}")
        return self._client
    
    def scan(self, limit: int = 100) -> list[QueryInfo]:
        """Scan for slow queries.
        
        Args:
            limit: Maximum number of queries to return
            
        Returns:
            List of QueryInfo objects for slow queries
        """
        lookback_time = datetime.utcnow() - timedelta(hours=self.lookback_hours)
        
        query = f"""
        SELECT
            job_id,
            query,
            user_email,
            start_time,
            end_time,
            total_bytes_processed,
            total_slot_ms,
            TIMESTAMP_DIFF(end_time, start_time, SECOND) as duration_seconds,
            project_id,
            referenced_tables,
            error_result.message as error_message,
            cache_hit,
            total_bytes_billed
        FROM
            `{self.project_id}.region-{self.region}.INFORMATION_SCHEMA.JOBS_BY_PROJECT`
        WHERE
            job_type = 'QUERY'
            AND state = 'DONE'
            AND creation_time >= @lookback_time
            AND TIMESTAMP_DIFF(end_time, start_time, SECOND) >= @duration_threshold
        ORDER BY
            duration_seconds DESC
        LIMIT @limit
        """
        
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter(
                    "lookback_time", "TIMESTAMP", lookback_time
                ),
                bigquery.ScalarQueryParameter(
                    "duration_threshold", "FLOAT64", self.duration_threshold_seconds
                ),
                bigquery.ScalarQueryParameter("limit", "INT64", limit),
            ]
        )
        
        try:
            results = self.client.query(query, job_config=job_config).result()
        except gcp_exceptions.Forbidden as e:
            raise QueryScannerError(
                f"Permission denied accessing INFORMATION_SCHEMA. "
                f"Ensure the service account has bigquery.jobs.list permission: {e}"
            )
        except gcp_exceptions.NotFound as e:
            raise QueryScannerError(
                f"INFORMATION_SCHEMA not found. Check project ID and region: {e}"
            )
        except Exception as e:
            raise QueryScannerError(f"Failed to query INFORMATION_SCHEMA: {e}")
        
        queries = []
        for row in results:
            try:
                # Handle potentially missing or null fields
                referenced_tables = []
                if row.referenced_tables:
                    for table in row.referenced_tables:
                        if table and hasattr(table, 'project_id'):
                            table_ref = f"{table.project_id}.{table.dataset_id}.{table.table_id}"
                            referenced_tables.append(table_ref)
                
                # Safely extract numeric fields with defaults
                total_bytes_processed = row.total_bytes_processed or 0
                total_slot_ms = row.total_slot_ms or 0
                total_bytes_billed = row.total_bytes_billed or 0
                duration_seconds = row.duration_seconds or 0.0
                
                query_info = QueryInfo(
                    job_id=row.job_id,
                    query=row.query or "",
                    user_email=row.user_email or "unknown",
                    start_time=row.start_time,
                    end_time=row.end_time,
                    total_bytes_processed=total_bytes_processed,
                    total_slot_ms=total_slot_ms,
                    duration_seconds=duration_seconds,
                    project_id=row.project_id,
                    referenced_tables=referenced_tables,
                    error_message=row.error_message,
                    cache_hit=row.cache_hit or False,
                    total_bytes_billed=total_bytes_billed,
                )
                queries.append(query_info)
            except Exception as e:
                # Log and skip malformed rows rather than failing entirely
                print(f"Warning: Skipping malformed query row {row.job_id}: {e}")
                continue
        
        return queries
    
    def get_query_by_id(self, job_id: str) -> Optional[QueryInfo]:
        """Get details for a specific query by job ID.
        
        Args:
            job_id: The BigQuery job ID
            
        Returns:
            QueryInfo if found, None otherwise
        """
        query = f"""
        SELECT
            job_id,
            query,
            user_email,
            start_time,
            end_time,
            total_bytes_processed,
            total_slot_ms,
            TIMESTAMP_DIFF(end_time, start_time, SECOND) as duration_seconds,
            project_id,
            referenced_tables,
            error_result.message as error_message,
            cache_hit,
            total_bytes_billed
        FROM
            `{self.project_id}.region-{self.region}.INFORMATION_SCHEMA.JOBS_BY_PROJECT`
        WHERE
            job_id = @job_id
        """
        
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("job_id", "STRING", job_id),
            ]
        )
        
        try:
            results = list(self.client.query(query, job_config=job_config).result())
        except gcp_exceptions.Forbidden as e:
            raise QueryScannerError(f"Permission denied: {e}")
        except Exception as e:
            raise QueryScannerError(f"Failed to fetch query details: {e}")
        
        if not results:
            return None
        
        row = results[0]
        
        try:
            referenced_tables = []
            if row.referenced_tables:
                for table in row.referenced_tables:
                    if table and hasattr(table, 'project_id'):
                        table_ref = f"{table.project_id}.{table.dataset_id}.{table.table_id}"
                        referenced_tables.append(table_ref)
            
            return QueryInfo(
                job_id=row.job_id,
                query=row.query or "",
                user_email=row.user_email or "unknown",
                start_time=row.start_time,
                end_time=row.end_time,
                total_bytes_processed=row.total_bytes_processed or 0,
                total_slot_ms=row.total_slot_ms or 0,
                duration_seconds=row.duration_seconds or 0.0,
                project_id=row.project_id,
                referenced_tables=referenced_tables,
                error_message=row.error_message,
                cache_hit=row.cache_hit or False,
                total_bytes_billed=row.total_bytes_billed or 0,
            )
        except Exception as e:
            raise QueryScannerError(f"Failed to parse query details: {e}")
