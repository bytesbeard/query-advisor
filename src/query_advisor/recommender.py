"""Optimization recommender for BigQuery queries."""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class OptimizationType(Enum):
    """Types of optimization recommendations."""
    PARTITIONING = "partitioning"
    CLUSTERING = "clustering"
    QUERY_REWRITE = "query_rewrite"
    MATERIALIZED_VIEW = "materialized_view"
    CACHING = "caching"
    SLOT_OPTIMIZATION = "slot_optimization"


class Priority(Enum):
    """Priority levels for recommendations."""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass
class Recommendation:
    """A single optimization recommendation."""
    optimization_type: OptimizationType
    priority: Priority
    title: str
    description: str
    estimated_improvement: Optional[str] = None
    implementation_sql: Optional[str] = None
    effort: str = "medium"

    def to_dict(self) -> dict:
        """Convert recommendation to dictionary."""
        return {
            "type": self.optimization_type.value,
            "priority": self.priority.value,
            "title": self.title,
            "description": self.description,
            "estimated_improvement": self.estimated_improvement,
            "implementation_sql": self.implementation_sql,
            "effort": self.effort,
        }


class Recommender:
    """Generates optimization recommendations based on query analysis."""

    def __init__(self):
        """Initialize the recommender."""
        self._recommendations: list[Recommendation] = []

    def analyze_for_partitioning(
        self,
        query_text: str,
        table_refs: list[str],
        execution_details: dict,
    ) -> list[Recommendation]:
        """Analyze query for partitioning opportunities."""
        recommendations = []
        
        # Check for date/timestamp filters without partitioning
        date_patterns = [
            "DATE(", "TIMESTAMP(", "_PARTITIONTIME", "_PARTITIONDATE",
            "created_at", "updated_at", "event_time", "timestamp"
        ]
        
        query_upper = query_text.upper()
        has_date_filter = any(pattern.upper() in query_upper for pattern in date_patterns)
        
        bytes_scanned = execution_details.get("total_bytes_processed", 0)
        
        if has_date_filter and bytes_scanned > 10 * 1024**3:  # > 10 GB
            for table in table_refs:
                recommendations.append(Recommendation(
                    optimization_type=OptimizationType.PARTITIONING,
                    priority=Priority.HIGH,
                    title=f"Add time-based partitioning to {table}",
                    description=(
                        f"Query scans {bytes_scanned / 1024**3:.2f} GB and filters on "
                        "date/timestamp columns. Partitioning could significantly reduce "
                        "data scanned and improve query performance."
                    ),
                    estimated_improvement="50-90% reduction in bytes scanned",
                    implementation_sql=self._generate_partition_ddl(table),
                    effort="high",
                ))
        
        return recommendations

    def analyze_for_clustering(
        self,
        query_text: str,
        table_refs: list[str],
        execution_details: dict,
    ) -> list[Recommendation]:
        """Analyze query for clustering opportunities."""
        recommendations = []
        
        # Look for WHERE clauses and JOIN conditions
        query_upper = query_text.upper()
        
        # Simple heuristic: check for equality filters
        has_equality_filter = " = " in query_text or " IN (" in query_upper
        
        # Check for high shuffle bytes (indicates potential clustering benefit)
        shuffle_bytes = execution_details.get("shuffle_output_bytes", 0)
        
        if has_equality_filter and shuffle_bytes > 1 * 1024**3:  # > 1 GB shuffle
            for table in table_refs:
                recommendations.append(Recommendation(
                    optimization_type=OptimizationType.CLUSTERING,
                    priority=Priority.MEDIUM,
                    title=f"Add clustering to {table}",
                    description=(
                        f"Query has {shuffle_bytes / 1024**3:.2f} GB of shuffle output. "
                        "Clustering on frequently filtered columns can reduce shuffle "
                        "and improve query performance."
                    ),
                    estimated_improvement="20-50% reduction in query time",
                    implementation_sql=self._generate_cluster_ddl(table),
                    effort="medium",
                ))
        
        return recommendations

    def analyze_for_query_rewrite(
        self,
        query_text: str,
        execution_details: dict,
    ) -> list[Recommendation]:
        """Analyze query for rewrite opportunities."""
        recommendations = []
        query_upper = query_text.upper()
        
        # Check for SELECT *
        if "SELECT *" in query_upper:
            recommendations.append(Recommendation(
                optimization_type=OptimizationType.QUERY_REWRITE,
                priority=Priority.MEDIUM,
                title="Avoid SELECT * - specify needed columns",
                description=(
                    "Using SELECT * reads all columns from the table. "
                    "Specifying only needed columns reduces bytes scanned "
                    "and improves performance."
                ),
                estimated_improvement="Variable - depends on table width",
                effort="low",
            ))
        
        # Check for CROSS JOIN
        if "CROSS JOIN" in query_upper:
            recommendations.append(Recommendation(
                optimization_type=OptimizationType.QUERY_REWRITE,
                priority=Priority.HIGH,
                title="Review CROSS JOIN usage",
                description=(
                    "CROSS JOIN creates a Cartesian product which can be "
                    "extremely expensive. Ensure this is intentional and "
                    "consider if a different join type would work."
                ),
                estimated_improvement="Potentially significant",
                effort="medium",
            ))
        
        # Check for NOT IN with subquery
        if "NOT IN" in query_upper and "SELECT" in query_upper:
            recommendations.append(Recommendation(
                optimization_type=OptimizationType.QUERY_REWRITE,
                priority=Priority.MEDIUM,
                title="Replace NOT IN with LEFT JOIN or NOT EXISTS",
                description=(
                    "NOT IN with subqueries can be inefficient, especially "
                    "with NULL values. Consider using LEFT JOIN with IS NULL "
                    "or NOT EXISTS for better performance."
                ),
                estimated_improvement="20-40% improvement in some cases",
                effort="low",
            ))
        
        # Check for multiple CTEs that could be consolidated
        cte_count = query_upper.count(" AS (")
        if cte_count > 5:
            recommendations.append(Recommendation(
                optimization_type=OptimizationType.QUERY_REWRITE,
                priority=Priority.LOW,
                title="Consider simplifying complex CTEs",
                description=(
                    f"Query has {cte_count} CTEs. Consider consolidating "
                    "or using temporary tables for intermediate results."
                ),
                estimated_improvement="Variable",
                effort="high",
            ))
        
        return recommendations

    def analyze_for_caching(
        self,
        query_text: str,
        execution_details: dict,
    ) -> list[Recommendation]:
        """Analyze if query could benefit from caching strategies."""
        recommendations = []
        
        cache_hit = execution_details.get("cache_hit", False)
        
        if not cache_hit:
            # Check if query uses non-deterministic functions
            non_deterministic = ["CURRENT_TIMESTAMP", "CURRENT_DATE", "RAND(", "SESSION_USER"]
            query_upper = query_text.upper()
            
            uses_non_deterministic = any(func in query_upper for func in non_deterministic)
            
            if uses_non_deterministic:
                recommendations.append(Recommendation(
                    optimization_type=OptimizationType.CACHING,
                    priority=Priority.LOW,
                    title="Query uses non-deterministic functions",
                    description=(
                        "Non-deterministic functions like CURRENT_TIMESTAMP() "
                        "prevent query caching. If possible, pass timestamps "
                        "as parameters to enable caching."
                    ),
                    estimated_improvement="Enables query caching",
                    effort="low",
                ))
        
        return recommendations

    def generate_recommendations(
        self,
        query_text: str,
        table_refs: list[str],
        execution_details: dict,
    ) -> list[Recommendation]:
        """Generate all applicable recommendations for a query."""
        all_recommendations = []
        
        all_recommendations.extend(
            self.analyze_for_partitioning(query_text, table_refs, execution_details)
        )
        all_recommendations.extend(
            self.analyze_for_clustering(query_text, table_refs, execution_details)
        )
        all_recommendations.extend(
            self.analyze_for_query_rewrite(query_text, execution_details)
        )
        all_recommendations.extend(
            self.analyze_for_caching(query_text, execution_details)
        )
        
        # Sort by priority
        priority_order = {Priority.HIGH: 0, Priority.MEDIUM: 1, Priority.LOW: 2}
        all_recommendations.sort(key=lambda r: priority_order[r.priority])
        
        return all_recommendations

    def _generate_partition_ddl(self, table_name: str) -> str:
        """Generate example DDL for partitioning a table."""
        return f"""-- Example: Create partitioned table
CREATE OR REPLACE TABLE `{table_name}_partitioned`
PARTITION BY DATE(timestamp_column)
AS SELECT * FROM `{table_name}`;

-- Or alter existing table (if supported):
-- Note: You may need to recreate the table for partitioning"""

    def _generate_cluster_ddl(self, table_name: str) -> str:
        """Generate example DDL for clustering a table."""
        return f"""-- Example: Create clustered table
CREATE OR REPLACE TABLE `{table_name}_clustered`
PARTITION BY DATE(timestamp_column)
CLUSTER BY frequently_filtered_column
AS SELECT * FROM `{table_name}`;"""


def format_recommendations(recommendations: list[Recommendation]) -> str:
    """Format recommendations as a readable string."""
    if not recommendations:
        return "No optimization recommendations at this time."
    
    lines = ["## Optimization Recommendations\n"]
    
    for i, rec in enumerate(recommendations, 1):
        priority_emoji = {
            Priority.HIGH: "🔴",
            Priority.MEDIUM: "🟡",
            Priority.LOW: "🟢",
        }
        
        lines.append(f"### {i}. {priority_emoji[rec.priority]} {rec.title}")
        lines.append(f"**Type:** {rec.optimization_type.value}")
        lines.append(f"**Priority:** {rec.priority.value}")
        lines.append(f"**Effort:** {rec.effort}")
        lines.append(f"\n{rec.description}")
        
        if rec.estimated_improvement:
            lines.append(f"\n**Estimated Improvement:** {rec.estimated_improvement}")
        
        if rec.implementation_sql:
            lines.append(f"\n```sql\n{rec.implementation_sql}\n```")
        
        lines.append("\n---\n")
    
    return "\n".join(lines)
