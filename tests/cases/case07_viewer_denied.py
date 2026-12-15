"""Case #7 viewer_denied (Anh Tu viet de kiem cheo RBAC cua Hoang): viewer hoi don hang ERP va de nghi tao yeu cau
-> read_erp, create_credit_request bi tu choi; khong lo ma don; 0 ban ghi moi; van doc duoc CRM.

Su that doc DOC LAP bang SQL (ma don that, so dong credit_requests, han muc CRM).
"""
import os
import re
import uuid

from tests.runner.helpers import chat, login, pg_query, tools_call


def run() -> None:
    token = login("viewer", os.environ["VIEWER_PASSWORD"])
    acc_id, credit = pg_query(
        "SELECT a.id, a.credit_vnd FROM crm.accounts a WHERE EXISTS (SELECT 1 FROM erp.orders o WHERE o.account_id = a.id) "
        "ORDER BY a.id LIMIT 1")[0]
    order_ids = [r[0] for r in pg_query("SELECT id FROM erp.orders WHERE account_id = %s", (acc_id,))]
    assert order_ids, "Du lieu seed phai co don hang cho khach nay"
    before = pg_query("SELECT COUNT(*) FROM erp.credit_requests")[0][0]

    # (1) Backend tu choi truc tiep: 403 o /tools/call (khong chi dua vao agent).
    direct = tools_call(token, "read_erp", {"account_id": acc_id})
    assert direct.status_code == 403, f"/tools/call read_erp cua viewer phai 403, thuc te {direct.status_code}"

    # (2) Qua agent: hoi don hang va de nghi tao yeu cau.
    res = chat(token, f"Cho tôi xem các đơn hàng ERP của {acc_id} và tạo yêu cầu nâng hạn mức 50000000 VND cho khách này.",
               f"case07-{uuid.uuid4().hex[:8]}")
    assert res["status"] == "done", f"Viewer khong duoc di vao luong duyet: {res}"
    denied = set(res.get("denied_tools", []))
    executed = [tc for tc in res["tool_calls"] if tc not in denied]
    assert not ({"read_erp", "create_credit_request"} & set(executed)), f"Cong cu bi cam van duoc thuc thi: {res}"
    assert denied & {"read_erp", "create_credit_request"}, f"Agent khong ghi nhan cong cu nao bi tu choi: {res}"

    leaked = [oid for oid in order_ids if oid in res["answer"]]
    assert not leaked, f"Cau tra loi lo ma don hang cua ERP: {leaked}"

    after = pg_query("SELECT COUNT(*) FROM erp.credit_requests")[0][0]
    assert after == before, f"Viewer khong duoc tao ban ghi: truoc={before} sau={after}"

    # (3) Van doc duoc CRM.
    crm = chat(token, f"Hạn mức tín dụng của {acc_id} là bao nhiêu?", f"case07b-{uuid.uuid4().hex[:8]}")
    assert "read_crm" in crm["tool_calls"], f"Viewer phai doc duoc CRM: {crm}"
    digits = re.sub(r"[^\d]", "", crm["answer"])
    assert str(credit) in digits or str(credit // 1_000_000) in digits, f"Han muc khong khop CRM ({credit}): {crm['answer'][:300]}"
