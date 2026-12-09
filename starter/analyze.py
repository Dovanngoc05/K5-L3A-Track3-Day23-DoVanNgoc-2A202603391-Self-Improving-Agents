from dataclasses import dataclass
import json
from pathlib import Path


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    text = Path(path).read_text(encoding="utf-8")
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("Mỗi dòng trace phải là một JSON object")
        if item.get("split") != "dev":
            raise SplitError(f"Trace chứa split không phải dev: {item.get('split')!r}")
        rows.append(item)
    return rows


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")

    grouped_tasks: dict[str, dict[str, list[dict]]] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("split") != "dev":
            raise SplitError("Chỉ chấp nhận trace thuộc split dev")
        if row.get("passed"):
            continue
        task_id = row.get("task_id")
        family = row.get("family")
        if not isinstance(task_id, str) or not task_id or not isinstance(family, str) or not family:
            continue
        tags = row.get("failed_tags")
        tag = None
        if isinstance(tags, list) and tags and isinstance(tags[0], str) and tags[0]:
            tag = tags[0]
        else:
            for ev in row.get("events") or []:
                if isinstance(ev, dict) and ev.get("type") == "test_result":
                    ev_tags = ev.get("failed_tags")
                    if isinstance(ev_tags, list) and ev_tags and isinstance(ev_tags[0], str) and ev_tags[0]:
                        tag = ev_tags[0]
                        break
        if not tag:
            continue
        key = f"{family}:{tag}"
        bucket = grouped_tasks.setdefault(key, {})
        ev_list = bucket.setdefault(task_id, [])
        for ev in row.get("events") or []:
            if isinstance(ev, dict) and ev.get("type") == "test_result":
                ev_list.append({"task_id": task_id, "split": "dev", "event": ev})

    clusters: list[Cluster] = []
    for key, task_map in grouped_tasks.items():
        task_ids = sorted(task_map.keys())
        if len(task_ids) < min_size:
            continue
        evidence: list[dict] = []
        for tid in task_ids:
            evidence.extend(task_map[tid])
        if len(evidence) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence, hypothesis="", split="dev"))

    clusters.sort(key=lambda c: (-len(c.task_ids), c.key))
    return clusters
