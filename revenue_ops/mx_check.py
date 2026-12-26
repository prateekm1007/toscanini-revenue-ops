"""Fail-closed MX-record pre-check for lead qualification.

Validates that an email address's domain publishes live mail-receiving DNS
records before a lead may be drafted or sent. Lookups go through a pluggable
resolver so unit tests stay offline and deterministic. The default resolver
uses standard Python sockets and the system DNS configuration.

This module never sends email.
"""

from __future__ import annotations

import random
import socket
import struct
from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

from revenue_ops.outreach_tracking import OutreachError


REASON_OK = None
REASON_MALFORMED_EMAIL = "malformed_email"
REASON_MALFORMED_DOMAIN = "malformed_domain"
REASON_NXDOMAIN = "nxdomain"
REASON_MISSING_MX = "missing_mx"
REASON_NULL_MX = "null_mx"
REASON_DNS_ERROR = "dns_error"

RCODE_NOERROR = "NOERROR"
RCODE_NXDOMAIN = "NXDOMAIN"
RCODE_SERVFAIL = "SERVFAIL"
RCODE_TIMEOUT = "TIMEOUT"
RCODE_ERROR = "ERROR"

_DNS_PORT = 53
_DNS_TIMEOUT_SECONDS = 3.0
_QTYPE_MX = 15
_QCLASS_IN = 1
_MAX_DOMAIN_LENGTH = 253
_MAX_LABEL_LENGTH = 63


class MxCheckError(OutreachError):
    """Base error for MX pre-check operations."""


class MxCheckFailedError(MxCheckError):
    """Raised when a lead fails the fail-closed MX pre-check."""

    def __init__(self, result: "MxCheckResult") -> None:
        self.result = result
        domain = result.domain or "unknown"
        reason = result.reason or "mx_check_failed"
        super().__init__(f"MX pre-check failed for domain {domain}: {reason}")


@dataclass(frozen=True)
class MxRecord:
    preference: int
    exchange: str


@dataclass(frozen=True)
class MxLookupResult:
    rcode: str
    records: tuple[MxRecord, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class MxCheckResult:
    ok: bool
    domain: str | None
    mx_hosts: tuple[str, ...]
    reason: str | None


class MxResolver(Protocol):
    """Pluggable MX lookup. Tests inject a fake; production uses system DNS."""

    def lookup_mx(self, domain: str) -> MxLookupResult:
        """Return MX records for ``domain`` without sending mail."""


MxResolverLike = MxResolver | Callable[[str], MxLookupResult]


def _fail(domain: str | None, reason: str) -> MxCheckResult:
    return MxCheckResult(ok=False, domain=domain, mx_hosts=(), reason=reason)


def _ok(domain: str, mx_hosts: Sequence[str]) -> MxCheckResult:
    return MxCheckResult(
        ok=True,
        domain=domain,
        mx_hosts=tuple(mx_hosts),
        reason=REASON_OK,
    )


def parse_email_domain(email: object) -> tuple[str | None, str | None, str | None]:
    """Return ``(normalized_email, domain, error_reason)``.

    ``error_reason`` is set when the address is malformed. The domain is
    lowercased and stripped of a trailing dot when parsing succeeds.
    """
    if not isinstance(email, str):
        return None, None, REASON_MALFORMED_EMAIL
    text = email.strip()
    if not text or text.count("@") != 1:
        return None, None, REASON_MALFORMED_EMAIL
    local, _, domain = text.partition("@")
    local = local.strip()
    domain = domain.strip().rstrip(".").lower()
    if not local or " " in local or not domain:
        return None, None, REASON_MALFORMED_EMAIL
    if not _domain_is_well_formed(domain):
        return None, domain or None, REASON_MALFORMED_DOMAIN
    return f"{local.lower()}@{domain}", domain, None


def _domain_is_well_formed(domain: str) -> bool:
    if not domain or len(domain) > _MAX_DOMAIN_LENGTH:
        return False
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False
    if "." not in domain:
        return False
    labels = domain.split(".")
    if len(labels) < 2:
        return False
    for label in labels:
        if not label or len(label) > _MAX_LABEL_LENGTH:
            return False
        if label.startswith("-") or label.endswith("-"):
            return False
        if not all(ch.isalnum() or ch == "-" for ch in label):
            return False
    tld = labels[-1]
    if tld.isdigit() or len(tld) < 2:
        return False
    return True


def _normalize_mx_host(exchange: str) -> str:
    return (exchange or "").strip().rstrip(".").lower()


def _is_null_mx(record: MxRecord) -> bool:
    host = _normalize_mx_host(record.exchange)
    return record.preference == 0 and host in {"", "."}


def _live_mx_hosts(records: Sequence[MxRecord]) -> tuple[str, ...]:
    hosts: list[str] = []
    seen: set[str] = set()
    ordered = sorted(records, key=lambda item: (item.preference, item.exchange))
    for record in ordered:
        if _is_null_mx(record):
            continue
        host = _normalize_mx_host(record.exchange)
        if not host or host in seen:
            continue
        seen.add(host)
        hosts.append(host)
    return tuple(hosts)


def _resolve_lookup(domain: str, resolver: MxResolverLike | None) -> MxLookupResult:
    active = DEFAULT_RESOLVER if resolver is None else resolver
    try:
        if hasattr(active, "lookup_mx"):
            result = active.lookup_mx(domain)  # type: ignore[union-attr]
        elif callable(active):
            result = active(domain)
        else:
            return MxLookupResult(rcode=RCODE_ERROR, error="invalid_resolver")
    except Exception as exc:  # fail closed on any resolver failure
        return MxLookupResult(rcode=RCODE_ERROR, error=str(exc) or "dns_error")
    if not isinstance(result, MxLookupResult):
        return MxLookupResult(rcode=RCODE_ERROR, error="invalid_resolver_result")
    return result


def check_email_mx(
    email: object,
    *,
    resolver: MxResolverLike | None = None,
) -> MxCheckResult:
    """Return a structured MX pre-check result. Fail closed on any doubt."""
    _normalized, domain, parse_error = parse_email_domain(email)
    if parse_error is not None:
        return _fail(domain, parse_error)
    assert domain is not None

    lookup = _resolve_lookup(domain, resolver)
    rcode = (lookup.rcode or "").upper()
    if rcode == RCODE_NXDOMAIN:
        return _fail(domain, REASON_NXDOMAIN)
    if rcode != RCODE_NOERROR:
        return _fail(domain, REASON_DNS_ERROR)

    records = tuple(lookup.records or ())
    if any(_is_null_mx(record) for record in records):
        return _fail(domain, REASON_NULL_MX)
    hosts = _live_mx_hosts(records)
    if not hosts:
        return _fail(domain, REASON_MISSING_MX)
    return _ok(domain, hosts)


def qualify_lead_email(
    email: object,
    *,
    resolver: MxResolverLike | None = None,
) -> MxCheckResult:
    """Raise ``MxCheckFailedError`` unless the address has live MX records."""
    result = check_email_mx(email, resolver=resolver)
    if not result.ok:
        raise MxCheckFailedError(result)
    return result


def _system_nameservers() -> tuple[str, ...]:
    servers: list[str] = []
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped.startswith("nameserver"):
                    continue
                parts = stripped.split()
                if len(parts) >= 2 and parts[1] not in servers:
                    servers.append(parts[1])
    except OSError:
        pass
    return tuple(servers)


def _encode_qname(domain: str) -> bytes:
    encoded = bytearray()
    for label in domain.rstrip(".").split("."):
        try:
            wire = label.encode("idna")
        except UnicodeError as exc:
            raise MxCheckError(f"domain label is not valid IDNA: {label}") from exc
        if not wire or len(wire) > _MAX_LABEL_LENGTH:
            raise MxCheckError("domain label length is invalid")
        encoded.append(len(wire))
        encoded.extend(wire)
    encoded.append(0)
    return bytes(encoded)


def _decode_name(packet: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumped = False
    cursor = offset
    end = offset
    seen: set[int] = set()
    while True:
        if cursor >= len(packet):
            raise MxCheckError("truncated DNS name")
        length = packet[cursor]
        if length == 0:
            cursor += 1
            if not jumped:
                end = cursor
            break
        if length & 0xC0 == 0xC0:
            if cursor + 1 >= len(packet):
                raise MxCheckError("truncated DNS compression pointer")
            pointer = ((length & 0x3F) << 8) | packet[cursor + 1]
            if pointer in seen:
                raise MxCheckError("DNS compression pointer loop")
            seen.add(pointer)
            if not jumped:
                end = cursor + 2
            cursor = pointer
            jumped = True
            continue
        if length & 0xC0:
            raise MxCheckError("invalid DNS label length")
        cursor += 1
        if cursor + length > len(packet):
            raise MxCheckError("truncated DNS label")
        labels.append(packet[cursor : cursor + length].decode("ascii", "replace"))
        cursor += length
        if not jumped:
            end = cursor
    return ".".join(labels).lower(), end


def _build_mx_query(domain: str, query_id: int) -> bytes:
    header = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    question = _encode_qname(domain) + struct.pack("!HH", _QTYPE_MX, _QCLASS_IN)
    return header + question


def parse_mx_response(packet: bytes, query_id: int | None = None) -> MxLookupResult:
    """Parse a DNS MX response packet into a lookup result."""
    if len(packet) < 12:
        return MxLookupResult(rcode=RCODE_ERROR, error="truncated_dns_header")
    resp_id, flags, qdcount, ancount, nscount, arcount = struct.unpack(
        "!HHHHHH", packet[:12]
    )
    if query_id is not None and resp_id != query_id:
        return MxLookupResult(rcode=RCODE_ERROR, error="dns_id_mismatch")
    rcode_num = flags & 0x000F
    if rcode_num == 3:
        return MxLookupResult(rcode=RCODE_NXDOMAIN)
    if rcode_num == 2:
        return MxLookupResult(rcode=RCODE_SERVFAIL, error="servfail")
    if rcode_num != 0:
        return MxLookupResult(rcode=RCODE_ERROR, error=f"dns_rcode_{rcode_num}")

    offset = 12
    try:
        for _ in range(qdcount):
            _name, offset = _decode_name(packet, offset)
            offset += 4
        records: list[MxRecord] = []
        remaining = ancount + nscount + arcount
        for index in range(remaining):
            _name, offset = _decode_name(packet, offset)
            if offset + 10 > len(packet):
                raise MxCheckError("truncated DNS resource record")
            rtype, rclass, _ttl, rdlength = struct.unpack(
                "!HHIH", packet[offset : offset + 10]
            )
            offset += 10
            rdata_offset = offset
            offset += rdlength
            if offset > len(packet):
                raise MxCheckError("truncated DNS rdata")
            if index >= ancount:
                continue
            if rtype != _QTYPE_MX or rclass != _QCLASS_IN:
                continue
            if rdlength < 3:
                raise MxCheckError("truncated MX rdata")
            preference = struct.unpack("!H", packet[rdata_offset : rdata_offset + 2])[0]
            exchange, _ = _decode_name(packet, rdata_offset + 2)
            records.append(MxRecord(preference=preference, exchange=exchange or "."))
    except MxCheckError as exc:
        return MxLookupResult(rcode=RCODE_ERROR, error=str(exc))
    return MxLookupResult(rcode=RCODE_NOERROR, records=tuple(records))


class SystemDnsMxResolver:
    """Production MX resolver using system DNS over UDP."""

    def __init__(
        self,
        *,
        nameservers: Sequence[str] | None = None,
        timeout_seconds: float = _DNS_TIMEOUT_SECONDS,
        port: int = _DNS_PORT,
    ) -> None:
        self.nameservers = tuple(nameservers) if nameservers is not None else None
        self.timeout_seconds = timeout_seconds
        self.port = port

    def lookup_mx(self, domain: str) -> MxLookupResult:
        nameservers = self.nameservers if self.nameservers is not None else _system_nameservers()
        if not nameservers:
            return MxLookupResult(rcode=RCODE_ERROR, error="no_system_nameservers")
        query_id = random.randint(0, 65535)
        try:
            query = _build_mx_query(domain, query_id)
        except MxCheckError as exc:
            return MxLookupResult(rcode=RCODE_ERROR, error=str(exc))

        last_error = "dns_error"
        for nameserver in nameservers:
            try:
                packet = _udp_query(query, nameserver, self.port, self.timeout_seconds)
            except TimeoutError:
                last_error = "dns_timeout"
                continue
            except OSError as exc:
                last_error = str(exc) or "dns_error"
                continue
            parsed = parse_mx_response(packet, query_id=query_id)
            if parsed.rcode != RCODE_ERROR or parsed.error != "dns_id_mismatch":
                return parsed
            last_error = parsed.error or "dns_error"
        if last_error == "dns_timeout":
            return MxLookupResult(rcode=RCODE_TIMEOUT, error=last_error)
        return MxLookupResult(rcode=RCODE_ERROR, error=last_error)


def _udp_query(query: bytes, nameserver: str, port: int, timeout_seconds: float) -> bytes:
    family = socket.AF_INET6 if ":" in nameserver else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout_seconds)
        sock.sendto(query, (nameserver, port))
        packet, _addr = sock.recvfrom(4096)
    return packet


DEFAULT_RESOLVER = SystemDnsMxResolver()
