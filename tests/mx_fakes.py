"""Offline MX resolver fakes. Synthetic domains only."""

from revenue_ops.mx_check import MxLookupResult, MxRecord, RCODE_NOERROR, RCODE_NXDOMAIN


class StaticMxResolver:
    """Deterministic in-memory MX resolver for unit tests."""

    def __init__(self, table: dict[str, MxLookupResult] | None = None) -> None:
        self.table = table or {}
        self.lookups: list[str] = []

    def lookup_mx(self, domain: str) -> MxLookupResult:
        self.lookups.append(domain)
        if domain in self.table:
            return self.table[domain]
        return MxLookupResult(
            rcode=RCODE_NOERROR,
            records=(MxRecord(preference=10, exchange=f"mx.{domain}"),),
        )


class FailingMxResolver:
    def lookup_mx(self, domain: str) -> MxLookupResult:
        raise RuntimeError(f"synthetic DNS failure for {domain}")


PASSING_MX_RESOLVER = StaticMxResolver()
NXDOMAIN_MX_RESOLVER = StaticMxResolver(
    {
        "missing.example.test": MxLookupResult(rcode=RCODE_NXDOMAIN),
        "example.test": MxLookupResult(rcode=RCODE_NXDOMAIN),
    }
)
