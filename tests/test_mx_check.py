import socket
import struct
import threading

import pytest

from revenue_ops.mx_check import (
    REASON_DNS_ERROR,
    REASON_MALFORMED_DOMAIN,
    REASON_MALFORMED_EMAIL,
    REASON_MISSING_MX,
    REASON_NULL_MX,
    REASON_NXDOMAIN,
    MxCheckFailedError,
    MxLookupResult,
    MxRecord,
    SystemDnsMxResolver,
    check_email_mx,
    parse_mx_response,
    qualify_lead_email,
)
from revenue_ops.outreach_tracking import OutreachTracker
from revenue_ops.send_gate import qualify_and_attach_draft, qualify_lead_for_drafting
from tests.mx_fakes import FailingMxResolver, StaticMxResolver


LIVE_DOMAIN = "mail.example.test"
LIVE_EMAIL = f"office@{LIVE_DOMAIN}"


def _resolver_for(domain: str, result: MxLookupResult) -> StaticMxResolver:
    return StaticMxResolver({domain: result})


def test_live_mx_records_pass() -> None:
    resolver = _resolver_for(
        LIVE_DOMAIN,
        MxLookupResult(
            rcode="NOERROR",
            records=(
                MxRecord(20, "mx2.mail.example.test."),
                MxRecord(10, "mx1.mail.example.test."),
            ),
        ),
    )
    result = check_email_mx(LIVE_EMAIL, resolver=resolver)
    assert result.ok is True
    assert result.domain == LIVE_DOMAIN
    assert result.mx_hosts == ("mx1.mail.example.test", "mx2.mail.example.test")
    assert result.reason is None
    assert resolver.lookups == [LIVE_DOMAIN]


@pytest.mark.parametrize(
    "email,reason,domain",
    [
        ("", REASON_MALFORMED_EMAIL, None),
        ("not-an-email", REASON_MALFORMED_EMAIL, None),
        ("office@", REASON_MALFORMED_EMAIL, None),
        ("@mail.example.test", REASON_MALFORMED_EMAIL, None),
        ("office@@mail.example.test", REASON_MALFORMED_EMAIL, None),
        ("office@localhost", REASON_MALFORMED_DOMAIN, "localhost"),
        ("office@bad_domain.example.test", REASON_MALFORMED_DOMAIN, "bad_domain.example.test"),
        ("office@-bad.example.test", REASON_MALFORMED_DOMAIN, "-bad.example.test"),
        (None, REASON_MALFORMED_EMAIL, None),
    ],
)
def test_malformed_email_or_domain_fails_closed(email, reason, domain) -> None:
    resolver = StaticMxResolver()
    result = check_email_mx(email, resolver=resolver)
    assert result.ok is False
    assert result.reason == reason
    assert result.domain == domain
    assert result.mx_hosts == ()
    assert resolver.lookups == []


def test_nxdomain_fails_closed() -> None:
    resolver = _resolver_for("missing.example.test", MxLookupResult(rcode="NXDOMAIN"))
    result = check_email_mx("office@missing.example.test", resolver=resolver)
    assert result.ok is False
    assert result.domain == "missing.example.test"
    assert result.mx_hosts == ()
    assert result.reason == REASON_NXDOMAIN


def test_missing_mx_records_fail_closed() -> None:
    resolver = _resolver_for(LIVE_DOMAIN, MxLookupResult(rcode="NOERROR", records=()))
    result = check_email_mx(LIVE_EMAIL, resolver=resolver)
    assert result.ok is False
    assert result.reason == REASON_MISSING_MX
    assert result.mx_hosts == ()


def test_null_mx_fails_closed() -> None:
    resolver = _resolver_for(
        "nomail.example.test",
        MxLookupResult(rcode="NOERROR", records=(MxRecord(0, "."),)),
    )
    result = check_email_mx("office@nomail.example.test", resolver=resolver)
    assert result.ok is False
    assert result.reason == REASON_NULL_MX
    assert result.domain == "nomail.example.test"


@pytest.mark.parametrize("rcode", ["SERVFAIL", "TIMEOUT", "ERROR"])
def test_dns_lookup_errors_fail_closed(rcode: str) -> None:
    resolver = _resolver_for(LIVE_DOMAIN, MxLookupResult(rcode=rcode, error="synthetic"))
    result = check_email_mx(LIVE_EMAIL, resolver=resolver)
    assert result.ok is False
    assert result.reason == REASON_DNS_ERROR


def test_resolver_exception_fails_closed() -> None:
    result = check_email_mx(LIVE_EMAIL, resolver=FailingMxResolver())
    assert result.ok is False
    assert result.reason == REASON_DNS_ERROR


def test_qualify_lead_email_raises_on_failure() -> None:
    resolver = _resolver_for(LIVE_DOMAIN, MxLookupResult(rcode="NXDOMAIN"))
    with pytest.raises(MxCheckFailedError) as exc:
        qualify_lead_email(LIVE_EMAIL, resolver=resolver)
    assert exc.value.result.reason == REASON_NXDOMAIN


def test_callable_resolver_is_supported() -> None:
    def resolver(domain: str) -> MxLookupResult:
        assert domain == LIVE_DOMAIN
        return MxLookupResult(
            rcode="NOERROR",
            records=(MxRecord(10, "mx.mail.example.test"),),
        )

    result = check_email_mx(LIVE_EMAIL, resolver=resolver)
    assert result.ok is True
    assert result.mx_hosts == ("mx.mail.example.test",)


def test_qualify_and_attach_draft_rejects_dead_domain() -> None:
    tracker = OutreachTracker()
    tracker.record_lead(
        lead_id="SYN-MX-001",
        business_name="Example Clinic",
        public_email="office@missing.example.test",
        preview_url="https://example.test/previews/example-clinic",
    )
    resolver = _resolver_for("missing.example.test", MxLookupResult(rcode="NXDOMAIN"))
    with pytest.raises(MxCheckFailedError):
        qualify_lead_for_drafting(tracker, "SYN-MX-001", mx_resolver=resolver)
    with pytest.raises(MxCheckFailedError):
        qualify_and_attach_draft(
            tracker,
            "SYN-MX-001",
            "primary",
            "draft-primary-mx-1",
            mx_resolver=resolver,
        )
    assert tracker.get_lead("SYN-MX-001").primary_draft_id is None


def test_qualify_and_attach_draft_accepts_live_mx() -> None:
    tracker = OutreachTracker()
    tracker.record_lead(
        lead_id="SYN-MX-002",
        business_name="Example Clinic",
        public_email=LIVE_EMAIL,
        preview_url="https://example.test/previews/example-clinic",
    )
    resolver = StaticMxResolver()
    attached = qualify_and_attach_draft(
        tracker,
        "SYN-MX-002",
        "primary",
        "draft-primary-mx-2",
        mx_resolver=resolver,
    )
    assert attached.primary_draft_id == "draft-primary-mx-2"


def _encode_name(name: str) -> bytes:
    encoded = bytearray()
    if name in {"", "."}:
        encoded.append(0)
        return bytes(encoded)
    for label in name.rstrip(".").split("."):
        raw = label.encode("ascii")
        encoded.append(len(raw))
        encoded.extend(raw)
    encoded.append(0)
    return bytes(encoded)


def _build_response(query: bytes, *, rcode: int = 0, records: tuple[tuple[int, str], ...] = ()) -> bytes:
    query_id = struct.unpack("!H", query[:2])[0]
    qdcount = 1
    ancount = len(records)
    flags = 0x8180 | rcode
    header = struct.pack("!HHHHHH", query_id, flags, qdcount, ancount, 0, 0)
    question = query[12:]
    answers = bytearray()
    for preference, exchange in records:
        answers.extend(b"\xc0\x0c")
        rdata = struct.pack("!H", preference) + _encode_name(exchange)
        answers.extend(struct.pack("!HHIH", 15, 1, 60, len(rdata)))
        answers.extend(rdata)
    return header + question + bytes(answers)


def test_parse_mx_response_reads_records_and_nxdomain() -> None:
    query = struct.pack("!HHHHHH", 1234, 0x0100, 1, 0, 0, 0) + _encode_name(LIVE_DOMAIN) + struct.pack("!HH", 15, 1)
    parsed = parse_mx_response(
        _build_response(query, records=((10, "mx.mail.example.test"),)),
        query_id=1234,
    )
    assert parsed.rcode == "NOERROR"
    assert parsed.records[0].exchange == "mx.mail.example.test"
    nx = parse_mx_response(_build_response(query, rcode=3), query_id=1234)
    assert nx.rcode == "NXDOMAIN"
    null_mx = parse_mx_response(_build_response(query, records=((0, "."),)), query_id=1234)
    assert null_mx.records[0].preference == 0
    assert null_mx.records[0].exchange in {".", ""}


def test_system_resolver_against_local_udp_fixture() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    stop = threading.Event()

    def serve() -> None:
        sock.settimeout(0.2)
        while not stop.is_set():
            try:
                query, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            sock.sendto(
                _build_response(query, records=((10, "mx.mail.example.test"),)),
                addr,
            )

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        resolver = SystemDnsMxResolver(nameservers=("127.0.0.1",), port=port, timeout_seconds=1.0)
        result = check_email_mx(LIVE_EMAIL, resolver=resolver)
        assert result.ok is True
        assert result.mx_hosts == ("mx.mail.example.test",)
    finally:
        stop.set()
        thread.join(timeout=1)
        sock.close()
