from collectionops.services.messaging import delivery_status


def test_rejected_template_blocks_delivery():
    cfg = {"daily_quota": 10, "active_template": "t", "templates": {"t": {"status": "REJECTED"}}}
    assert delivery_status(cfg, opted_out=False, sent_today=0) == "TEMPLATE_REJECTED"


def test_opt_out_wins():
    cfg = {"daily_quota": 10, "active_template": "t", "templates": {"t": {"status": "APPROVED"}}}
    assert delivery_status(cfg, opted_out=True, sent_today=0) == "OPTED_OUT"
