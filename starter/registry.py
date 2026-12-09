from pathlib import Path
import shutil
import tempfile

# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label, snapshot
from tools import lock as candidate_lock


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    if approve is not True or version != "v1":
        raise ReleaseBlocked("Cần phê duyệt tường minh và phiên bản v1")

    lock = Path(lock)
    gate_report = Path(gate_report)
    workspace = lock.parent.parent
    registry = workspace / "versions"

    try:
        locked = candidate_lock.verify(workspace, lock)
        lock_digest = file_hash(lock)
        report = read_json(gate_report)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReleaseBlocked(f"Không xác minh được khóa hoặc biên bản gate: {exc}") from exc

    if (
        not isinstance(report, dict)
        or report.get("decision") != "ACCEPT"
        or report.get("exit_code") != 0
        or report.get("lock_hash") != lock_digest
        or report.get("cand_hash") != locked.get("cand_hash")
        or report.get("prereg_hash") != locked.get("prereg_hash")
    ):
        raise ReleaseBlocked("Biên bản gate không đạt ACCEPT hoặc không khớp khóa")

    try:
        cand_src = candidate_lock.candidate_path(workspace, locked["candidate"])
    except (OSError, ValueError, KeyError) as exc:
        raise ReleaseBlocked(f"Đường dẫn ứng viên không hợp lệ: {exc}") from exc

    with tempfile.TemporaryDirectory(prefix="t3d23-release-") as tmp:
        staged = Path(tmp) / version
        try:
            shutil.copytree(cand_src, staged)
            state_path = staged / "state.json"
            state = read_json(state_path)
            if state.get("state_schema") != 1 or state.get("trace_schema") != 1:
                raise ReleaseBlocked("Schema state không tương thích")
            state["memory_sha256"] = file_hash(staged / "memory.jsonl")
            write_json(state_path, state)
            snap_hash = tree_hash(staged)
        except ReleaseBlocked:
            raise
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ReleaseBlocked(f"Không thể chuẩn bị snapshot v1: {exc}") from exc

        try:
            smoke_res = smoke(staged, workspace)
        except Exception as exc:
            raise ReleaseBlocked(f"Lỗi khi chạy smoke: {exc}") from exc

        if not isinstance(smoke_res, dict) or smoke_res.get("passed") != 3 or smoke_res.get("total") != 3:
            raise ReleaseBlocked(f"Smoke không đạt 3/3: {smoke_res}")

        target_dir = registry / version
        if target_dir.exists():
            if not target_dir.is_dir() or target_dir.is_symlink() or tree_hash(target_dir) != snap_hash:
                raise ReleaseBlocked("Snapshot v1 đã tồn tại với nội dung khác")
        else:
            shutil.copytree(staged, target_dir)

        write_json(registry / f"{version}.sha256.json", {"snapshot_hash": snap_hash})
        snapshot(registry, version)
        atomic_text(registry / "ACTIVE", f"{version}\n")

    return {"active": version, "smoke": smoke_label(smoke_res), "snapshot_hash": snap_hash}


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    registry_dir = Path(registry_dir)
    snap_path, state = snapshot(registry_dir, to)

    try:
        smoke_res = smoke(snap_path)
    except Exception as exc:
        raise ReleaseBlocked(f"Lỗi khi chạy smoke lúc rollback: {exc}") from exc

    if not isinstance(smoke_res, dict) or smoke_res.get("passed") != 3 or smoke_res.get("total") != 3:
        raise ReleaseBlocked(f"Smoke rollback không đạt 3/3: {smoke_res}")

    active_path = registry_dir / "ACTIVE"
    current = active_path.read_text(encoding="utf-8").strip() if active_path.is_file() else ""
    if current != to:
        atomic_text(active_path, f"{to}\n")

    return {
        "active": to,
        "smoke": smoke_label(smoke_res),
        "state_restored": True,
        "state_sha256": file_hash(snap_path / "state.json"),
        "memory_sha256": state["memory_sha256"],
    }
