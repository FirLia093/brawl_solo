"""Release gate for the integrated candidate. Reviewed together with the competition freeze."""

def require_approved_release():
    raise ValueError("等待正式陪练及最终冻结：设备和编译 VM 安全验收尚未签收。本版只允许模拟赛事。")
