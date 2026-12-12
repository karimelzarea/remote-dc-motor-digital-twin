from net import protocol
from net.udp_link import SeqTracker


def test_roundtrip_all_messages():
    for msg in (protocol.make_cmd(1, 3.0), protocol.make_state(2, 0.5, 1.0, 0.1, 1),
                protocol.make_ui_telemetry(3, r=1, omega=0, theta=0, u=0, error=1, rtt_ms=None,
                                           sent=1, received=0, lost=0),
                protocol.make_ui_config(4, delay_ms=40)):
        assert protocol.decode(protocol.encode(msg)) == msg


def test_bad_lines_are_rejected():
    assert protocol.decode(b"not json") is None
    assert protocol.decode(b'{"type":"cmd","seq":1}') is None      # missing fields
    assert protocol.decode(b'{"type":"nope","seq":1}') is None
    assert protocol.decode(b"[1,2]") is None


def test_seq_tracker_counts_loss_and_reorder():
    t = SeqTracker()
    assert [t.accept(s) for s in (1, 2, 4, 3, 5)] == [True, True, True, False, True]
    assert t.reordered == 1 and t.lost == 0 and t.last_seq == 5
    t.accept(8)
    assert t.lost == 2
