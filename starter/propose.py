import json
from pathlib import Path
import re
import shutil

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.contracts import atomic_text
from harness.proposals import Proposal, parse_proposal, write_candidate_record

_EVENT_KEYS = ("suite", "passed", "attempt", "failed_tags")


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if isinstance(max_cards, bool) or not isinstance(max_cards, int) or max_cards < 0:
        raise ValueError("max_cards phải là số nguyên không âm")

    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Chỉ chấp nhận cụm lỗi từ tập dev")
        for item in cluster.get("evidence") or []:
            if isinstance(item, dict) and item.get("split") not in (None, "dev"):
                raise ValueError("Chỉ chấp nhận bằng chứng từ tập dev")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        events: list[dict] = []
        for item in cluster.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            ev = item.get("event")
            if isinstance(ev, dict):
                events.append({k: ev[k] for k in _EVENT_KEYS if k in ev})
        task_ids = cluster.get("task_ids") or []
        cards.append({
            "key": cluster["key"],
            "count": len(task_ids),
            "events": events,
        })

    config_dir = Path(config_dir)
    config: dict[str, str] = {}
    prompt_path = config_dir / "system_prompt.md"
    if prompt_path.is_file() and not prompt_path.is_symlink():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")
    skills_dir = config_dir / "skills"
    if skills_dir.is_dir() and not skills_dir.is_symlink():
        for skill_path in sorted(skills_dir.glob("*.md")):
            if skill_path.is_file() and not skill_path.is_symlink():
                config[f"skills/{skill_path.name}"] = skill_path.read_text(encoding="utf-8")
    memory_path = config_dir / "memory.jsonl"
    if memory_path.is_file() and not memory_path.is_symlink():
        config["memory.jsonl"] = memory_path.read_text(encoding="utf-8")

    payload = {"split": "dev", "cards": cards, "config": config}
    return [
        {
            "role": "system",
            "content": (
                "Propose exactly one targeted configuration change based only on the dev failure cards "
                "and current v0 config. Return a single JSON object with keys: change_type, target_file, "
                "content, target_cluster, hypothesis, predicted_delta_pp, predicted_token_change_pct."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)

    if out_dir.exists():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    if not isinstance(proposal, Proposal):
        raise ValueError("Proposal không hợp lệ")

    kind = proposal.change_type
    target_rel = proposal.target_file
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Nội dung thay đổi rỗng")

    if kind == "edit_prompt":
        if target_rel != "system_prompt.md":
            raise ValueError("edit_prompt chỉ được sửa system_prompt.md")
        before = (base_dir / target_rel).read_text(encoding="utf-8")
        after = proposal.content.replace("\r\n", "\n")
        if before.replace("\r\n", "\n") == after:
            raise ValueError("Thay đổi rỗng trên system_prompt.md")
    elif kind == "add_skill":
        if not re.fullmatch(r"skills/[\w-]+\.md", target_rel):
            raise ValueError("Đường dẫn skill không hợp lệ")
        if (base_dir / target_rel).exists():
            raise ValueError(f"Skill đã tồn tại: {target_rel}")
        before = ""
        after = proposal.content.replace("\r\n", "\n")
        if not after.strip():
            raise ValueError("Nội dung skill rỗng")
    elif kind == "add_memory":
        if target_rel != "memory.jsonl":
            raise ValueError("add_memory chỉ được sửa memory.jsonl")
        raw_lines = [line.strip() for line in proposal.content.strip().splitlines() if line.strip()]
        if not (1 <= len(raw_lines) <= 5):
            raise ValueError("add_memory cần từ 1 đến 5 dòng JSON object")
        for line in raw_lines:
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError("Mỗi dòng memory phải là JSON object")
        mem_path = base_dir / target_rel
        before = mem_path.read_text(encoding="utf-8") if mem_path.exists() else ""
        before_norm = before.replace("\r\n", "\n")
        prefix = before_norm if (not before_norm or before_norm.endswith("\n")) else before_norm + "\n"
        after = prefix + "\n".join(raw_lines) + "\n"
        if after == before_norm:
            raise ValueError("Thay đổi rỗng trên memory.jsonl")
    else:
        raise ValueError(f"change_type không hợp lệ: {kind!r}")

    shutil.copytree(base_dir, out_dir)
    target_path = out_dir / target_rel
    target_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_text(target_path, after)
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
