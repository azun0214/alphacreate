#!/usr/bin/env python3
"""批次將 PNG 圖檔中的黑色背景利用 Flood Fill 轉換為透明，並輸出至同一資料夾。

使用方式：
    python3 black_to_transparent.py <資料夾路徑>
    python3 black_to_transparent.py ./images --threshold 20 --defringe
    python3 black_to_transparent.py ./images --fill-holes --defringe --res180
    python3 black_to_transparent.py ./images --fill-holes --defringe --res320
    python3 black_to_transparent.py ./images --erode 1 --res180
    python3 black_to_transparent.py ./images --overwrite
"""

from __future__ import annotations

import argparse
from collections import Counter, deque
from pathlib import Path
import sys

try:
    from PIL import Image, ImageOps
except ImportError:
    print(
        "錯誤：找不到 Pillow 套件，請先安裝：pip install -r requirements.txt（或 pip install Pillow）",
        file=sys.stderr,
    )
    sys.exit(1)


def _iter_neighbors_4(idx: int, width: int, height: int) -> tuple[int, ...]:
    x = idx % width
    y = idx // width
    neighbors: list[int] = []
    if x > 0:
        neighbors.append(idx - 1)
    if x + 1 < width:
        neighbors.append(idx + 1)
    if y > 0:
        neighbors.append(idx - width)
    if y + 1 < height:
        neighbors.append(idx + width)
    return tuple(neighbors)


def _defringe_boundary(
    data: bytearray,
    bg_mask: bytearray,
    boundary: list[int],
    width: int,
    height: int,
    radius: int,
) -> int:
    """對透明交界處往內 radius 像素執行去黑邊（Color Decontamination）與半透明柔化。

    將黑底反鋸齒造成的深灰過渡像素，依據相鄰內部前景色彩還原為原色並轉為對應 Alpha。
    """
    if radius <= 0 or not boundary:
        return 0

    total_pixels = width * height
    # 0 表示未標記的內部前景像素（距離 > radius）；1..radius 表示待去黑邊的邊緣帶
    ring_dist = bytearray(total_pixels)
    candidates: list[int] = []
    current_ring = [
        idx for idx in boundary if not bg_mask[idx] and data[idx * 4 + 3] > 0
    ]

    for dist in range(1, radius + 1):
        if not current_ring:
            break
        next_ring: list[int] = []
        for idx in current_ring:
            if ring_dist[idx] != 0:
                continue
            ring_dist[idx] = dist
            candidates.append(idx)

        if dist < radius:
            for idx in current_ring:
                for n_idx in _iter_neighbors_4(idx, width, height):
                    if (
                        not bg_mask[n_idx]
                        and ring_dist[n_idx] == 0
                        and data[n_idx * 4 + 3] > 0
                    ):
                        next_ring.append(n_idx)
        current_ring = next_ring

    if not candidates:
        return 0

    orig = bytes(data)
    win = radius + 1
    defringed_count = 0

    for idx in candidates:
        d = ring_dist[idx]
        cx = idx % width
        cy = idx // width

        y0 = max(0, cy - win)
        y1 = min(height - 1, cy + win)
        x0 = max(0, cx - win)
        x1 = min(width - 1, cx + win)

        # 優先取周圍乾淨的內部前景像素（ring_dist == 0）作為目標原色參考
        sum_r = sum_g = sum_b = sum_w = 0.0
        fb_r = fb_g = fb_b = fb_w = 0.0

        for ny in range(y0, y1 + 1):
            row_base = ny * width
            dy = ny - cy
            dy2 = dy * dy
            for nx in range(x0, x1 + 1):
                if nx == cx and ny == cy:
                    continue
                n_idx = row_base + nx
                if bg_mask[n_idx]:
                    continue
                n_off = n_idx * 4
                if orig[n_off + 3] == 0:
                    continue
                dx = nx - cx
                w = 1.0 / (dx * dx + dy2)
                n_dist = ring_dist[n_idx]
                if n_dist == 0:
                    sum_r += orig[n_off] * w
                    sum_g += orig[n_off + 1] * w
                    sum_b += orig[n_off + 2] * w
                    sum_w += w
                elif n_dist > d:
                    fb_r += orig[n_off] * w
                    fb_g += orig[n_off + 1] * w
                    fb_b += orig[n_off + 2] * w
                    fb_w += w

        if sum_w > 0.0:
            r_fg = sum_r / sum_w
            g_fg = sum_g / sum_w
            b_fg = sum_b / sum_w
        elif fb_w > 0.0:
            r_fg = fb_r / fb_w
            g_fg = fb_g / fb_w
            b_fg = fb_b / fb_w
        else:
            continue

        fg_norm_sq = r_fg * r_fg + g_fg * g_fg + b_fg * b_fg
        if fg_norm_sq < 1.0:
            continue

        off = idx * 4
        r = orig[off]
        g = orig[off + 1]
        b = orig[off + 2]
        a = orig[off + 3]

        # 計算該像素沿著 (0,0,0) -> (r_fg, g_fg, b_fg) 方向的覆蓋率 alpha
        alpha = (r * r_fg + g * g_fg + b * b_fg) / fg_norm_sq
        if alpha >= 0.96:
            continue
        if alpha < 0.0:
            alpha = 0.0

        # 檢查色相偏差，避免誤改與參考前景完全不同色系的像素
        err = max(
            abs(r - alpha * r_fg),
            abs(g - alpha * g_fg),
            abs(b - alpha * b_fg),
        )
        if err > 50.0:
            continue

        new_a = min(255, max(0, round(a * alpha)))
        if new_a == 0:
            data[off] = 0
            data[off + 1] = 0
            data[off + 2] = 0
            data[off + 3] = 0
        else:
            one_minus = 1.0 - alpha
            data[off] = min(255, max(0, round(r + one_minus * r_fg)))
            data[off + 1] = min(255, max(0, round(g + one_minus * g_fg)))
            data[off + 2] = min(255, max(0, round(b + one_minus * b_fg)))
            data[off + 3] = new_a
        defringed_count += 1

    return defringed_count


def _collect_existing_outer_transparent(
    data: bytearray,
    width: int,
    height: int,
) -> tuple[bytearray, list[int]]:
    """若圖片外圍已經是透明的，從四邊找出外圍透明區域與其前景邊界。"""
    total_pixels = width * height
    outer_bg = bytearray(total_pixels)
    queue: deque[int] = deque()

    def try_seed(x: int, y: int) -> None:
        idx = y * width + x
        if not outer_bg[idx] and data[idx * 4 + 3] < 128:
            outer_bg[idx] = 1
            queue.append(idx)

    for x in range(width):
        try_seed(x, 0)
        try_seed(x, height - 1)
    for y in range(1, height - 1):
        try_seed(0, y)
        try_seed(width - 1, y)

    boundary_seen = bytearray(total_pixels)
    boundary: list[int] = []
    while queue:
        idx = queue.popleft()
        for n_idx in _iter_neighbors_4(idx, width, height):
            if outer_bg[n_idx]:
                continue
            if data[n_idx * 4 + 3] < 128:
                outer_bg[n_idx] = 1
                queue.append(n_idx)
            elif not boundary_seen[n_idx]:
                boundary_seen[n_idx] = 1
                boundary.append(n_idx)

    return outer_bg, boundary


def _fill_enclosed_black_holes(
    data: bytearray,
    bg_mask: bytearray,
    boundary: list[int],
    boundary_seen: bytearray | None,
    width: int,
    height: int,
    threshold: int,
    use_8: bool,
) -> tuple[int, int]:
    """偵測並移除被與外框同色邊框包圍的封閉黑色空洞。

    透過比較外圍透明交界處往內 sample_dist 像素的邊框主色（例如貼紙米白外框），
    僅清除周圍環狀像素皆與外框同色的封閉黑色空洞，避免誤刪主體內部的頭髮、五官與黑線。

    Returns:
        (清除的空洞像素數, 偵測到的空洞數量)
    """
    total_pixels = width * height
    sample_dist = max(2, min(width, height) // 180)
    outer_sample_dist = sample_dist + 1
    min_area = max(8, total_pixels // 5000)

    ref_bg = bg_mask
    ref_boundary = boundary
    if len(ref_boundary) < (width + height) // 4:
        existing_bg, existing_boundary = _collect_existing_outer_transparent(
            data, width, height
        )
        if len(existing_boundary) > len(ref_boundary):
            ref_bg = existing_bg
            ref_boundary = existing_boundary
    if not ref_boundary:
        return 0, 0

    # 1. 從外圍交界往內走 outer_sample_dist 像素，以主色群聚（mode cluster）估計外框主色，
    #    避免外圍飄浮的白色蒸氣／水滴等裝飾物拉偏整體中位數。
    dist = bytearray(total_pixels)
    q: deque[int] = deque()
    for idx in ref_boundary:
        if not ref_bg[idx] and dist[idx] == 0:
            dist[idx] = 1
            q.append(idx)

    ring_colors: list[tuple[int, int, int]] = []
    while q:
        cur = q.popleft()
        d = dist[cur]
        if d == outer_sample_dist:
            off = cur * 4
            if data[off + 3] > 240:
                ring_colors.append((data[off], data[off + 1], data[off + 2]))
            continue
        for n_idx in _iter_neighbors_4(cur, width, height):
            if not ref_bg[n_idx] and dist[n_idx] == 0:
                dist[n_idx] = d + 1
                q.append(n_idx)

    if len(ring_colors) < 10:
        return 0, 0

    # 以 8 為色階格點找數量最多的 3x3x3 主色群聚（把米白框與純白蒸氣／水滴乾淨分群）
    bins = Counter((r >> 3, g >> 3, b >> 3) for r, g, b in ring_colors)
    best_bin = max(
        bins.keys(),
        key=lambda b: sum(
            bins.get((b[0] + dr, b[1] + dg, b[2] + db), 0)
            for dr in (-1, 0, 1)
            for dg in (-1, 0, 1)
            for db in (-1, 0, 1)
        ),
    )
    cluster = [
        c
        for c in ring_colors
        if abs((c[0] >> 3) - best_bin[0]) <= 1
        and abs((c[1] >> 3) - best_bin[1]) <= 1
        and abs((c[2] >> 3) - best_bin[2]) <= 1
    ]
    rs = sorted(c[0] for c in cluster)
    gs = sorted(c[1] for c in cluster)
    bs = sorted(c[2] for c in cluster)
    mid = len(cluster) // 2
    br, bgc, bb = rs[mid], gs[mid], bs[mid]

    # 若外框本身接近黑色，無法靠外框色區分空洞與主體
    if max(br, bgc, bb) <= max(threshold + 30, 50):
        return 0, 0

    color_tol = 28
    chroma_tol = 14
    br_b = br - bb
    bg_b = bgc - bb
    br_g = br - bgc

    def matches_border(r: int, g: int, b: int) -> bool:
        return (
            abs(r - br) <= color_tol
            and abs(g - bgc) <= color_tol
            and abs(b - bb) <= color_tol
            and abs((r - b) - br_b) <= chroma_tol
            and abs((g - b) - bg_b) <= chroma_tol
            and abs((r - g) - br_g) <= chroma_tol
        )

    outer_consistency = sum(
        1 for r, g, b in ring_colors if matches_border(r, g, b)
    ) / len(ring_colors)
    if outer_consistency < 0.35:
        return 0, 0

    # 2. 掃描所有剩餘的封閉黑色連通區塊
    hole_threshold = max(threshold, 20)

    def is_hole_black(pixel_idx: int) -> bool:
        off = pixel_idx * 4
        return (
            data[off + 3] > 200
            and data[off] <= hole_threshold
            and data[off + 1] <= hole_threshold
            and data[off + 2] <= hole_threshold
        )

    visited = bytearray(total_pixels)
    removed_pixels = 0
    holes_found = 0

    for idx in range(total_pixels):
        if visited[idx] or ref_bg[idx] or not is_hole_black(idx):
            continue

        comp_q: deque[int] = deque([idx])
        visited[idx] = 1
        comp: list[int] = []
        comp_set: set[int] = set()
        min_x = max_x = idx % width
        min_y = max_y = idx // width

        while comp_q:
            cur = comp_q.popleft()
            comp.append(cur)
            comp_set.add(cur)
            cx = cur % width
            cy = cur // width
            if cx < min_x:
                min_x = cx
            elif cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            elif cy > max_y:
                max_y = cy

            for n_idx in _iter_neighbors_4(cur, width, height):
                if not visited[n_idx] and not ref_bg[n_idx] and is_hole_black(n_idx):
                    visited[n_idx] = 1
                    comp_q.append(n_idx)
            if use_8:
                for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < width and 0 <= ny < height:
                        n_idx = ny * width + nx
                        if (
                            not visited[n_idx]
                            and not ref_bg[n_idx]
                            and is_hole_black(n_idx)
                        ):
                            visited[n_idx] = 1
                            comp_q.append(n_idx)

        if len(comp) < min_area or (max_x - min_x + 1) < 2 or (max_y - min_y + 1) < 2:
            continue

        # 3. 從該黑色區塊往外擴展 sample_dist 像素，檢查外圍環狀像素是否幾乎全是外框色
        shell_dist: dict[int, int] = {}
        shell_q: deque[int] = deque()
        immediate_neighbors: list[int] = []

        for cur in comp:
            for n_idx in _iter_neighbors_4(cur, width, height):
                if n_idx not in comp_set and n_idx not in shell_dist:
                    shell_dist[n_idx] = 1
                    shell_q.append(n_idx)
                    immediate_neighbors.append(n_idx)

        shell_ring: list[int] = []
        while shell_q:
            cur = shell_q.popleft()
            d = shell_dist[cur]
            if d == sample_dist:
                shell_ring.append(cur)
                continue
            for n_idx in _iter_neighbors_4(cur, width, height):
                if n_idx not in comp_set and n_idx not in shell_dist:
                    shell_dist[n_idx] = d + 1
                    shell_q.append(n_idx)

        if not shell_ring:
            continue

        matched = 0
        for s_idx in shell_ring:
            off = s_idx * 4
            if ref_bg[s_idx] or matches_border(data[off], data[off + 1], data[off + 2]):
                matched += 1

        if matched / len(shell_ring) < 0.72:
            continue

        # 確認為封閉背景空洞：轉為透明並將周圍邊界加入後續 erode / defringe 處理
        holes_found += 1
        for cur in comp:
            bg_mask[cur] = 1
            off = cur * 4
            data[off] = 0
            data[off + 1] = 0
            data[off + 2] = 0
            data[off + 3] = 0
            removed_pixels += 1

        if boundary_seen is not None:
            for n_idx in immediate_neighbors:
                if (
                    not bg_mask[n_idx]
                    and not boundary_seen[n_idx]
                    and data[n_idx * 4 + 3] > 0
                ):
                    boundary_seen[n_idx] = 1
                    boundary.append(n_idx)

    return removed_pixels, holes_found


def flood_fill_black_to_transparent(
    image: Image.Image,
    threshold: int = 15,
    connectivity: int = 4,
    seed_mode: str = "corners",
    erode: int = 0,
    defringe: int = 0,
    fill_holes: bool = False,
) -> tuple[Image.Image, int]:
    """使用廣度優先搜尋 (BFS) Flood Fill 將與邊界相連的黑色區域轉為透明。

    Args:
        image: 來源 PIL Image。
        threshold: 黑色容許門檻值 (0-255)。當 R, G, B 皆 <= threshold 時視為黑色。
        connectivity: 連通方式，4（上下左右）或 8（含斜角）。
        seed_mode: 起始種子點模式，"corners"（四個角落，預設）、"top-sides"（上左右三邊）或 "edges"（四條邊界）。
        erode: 去背後沿透明交界處往內收縮的像素數（預設 0 表示不收縮）。
        defringe: 去背後對交界處往內執行去黑邊柔化的像素寬度（預設 0 表示關閉）。
        fill_holes: 是否自動偵測並移除被貼紙外框包圍的內部封閉黑色空洞。

    Returns:
        (處理後的 RGBA Image, 轉為透明或柔化的像素數量)
    """
    rgba = image.convert("RGBA")
    width, height = rgba.size
    if width == 0 or height == 0:
        return rgba, 0

    data = bytearray(rgba.tobytes())
    total_pixels = width * height
    bg_mask = bytearray(total_pixels)
    queue: deque[int] = deque()

    def is_target_black(pixel_idx: int) -> bool:
        offset = pixel_idx * 4
        return (
            data[offset + 3] > 0
            and data[offset] <= threshold
            and data[offset + 1] <= threshold
            and data[offset + 2] <= threshold
        )

    def try_seed(x: int, y: int) -> None:
        idx = y * width + x
        if not bg_mask[idx] and is_target_black(idx):
            bg_mask[idx] = 1
            queue.append(idx)

    if seed_mode == "corners":
        for x, y in (
            (0, 0),
            (width - 1, 0),
            (0, height - 1),
            (width - 1, height - 1),
        ):
            try_seed(x, y)
    elif seed_mode == "top-sides":
        # 從上、左、右三邊尋找黑色像素（排除底邊，避免半身像底部衣服／領帶黑線被滲入）
        for x in range(width):
            try_seed(x, 0)
        for y in range(1, height):
            try_seed(0, y)
            try_seed(width - 1, y)
    else:
        # 從四條邊界尋找黑色像素作為 Flood Fill 起始點
        for x in range(width):
            try_seed(x, 0)
            try_seed(x, height - 1)
        for y in range(1, height - 1):
            try_seed(0, y)
            try_seed(width - 1, y)

    use_8 = connectivity == 8
    need_boundary = erode > 0 or defringe > 0 or fill_holes
    boundary_seen = bytearray(total_pixels) if need_boundary else None
    boundary: list[int] = []
    changed_count = 0

    def handle_neighbor(n_idx: int) -> None:
        if bg_mask[n_idx]:
            return
        if is_target_black(n_idx):
            bg_mask[n_idx] = 1
            queue.append(n_idx)
        elif need_boundary and boundary_seen is not None and not boundary_seen[n_idx]:
            if data[n_idx * 4 + 3] > 0:
                boundary_seen[n_idx] = 1
                boundary.append(n_idx)

    while queue:
        idx = queue.popleft()
        offset = idx * 4
        data[offset] = 0
        data[offset + 1] = 0
        data[offset + 2] = 0
        data[offset + 3] = 0
        changed_count += 1

        x = idx % width
        y = idx // width

        # 4-連通鄰居
        if x > 0:
            handle_neighbor(idx - 1)
        if x + 1 < width:
            handle_neighbor(idx + 1)
        if y > 0:
            handle_neighbor(idx - width)
        if y + 1 < height:
            handle_neighbor(idx + width)

        # 8-連通額外斜角鄰居
        if use_8:
            if x > 0 and y > 0:
                handle_neighbor(idx - width - 1)
            if x + 1 < width and y > 0:
                handle_neighbor(idx - width + 1)
            if x > 0 and y + 1 < height:
                handle_neighbor(idx + width - 1)
            if x + 1 < width and y + 1 < height:
                handle_neighbor(idx + width + 1)

    # 步驟 1.5：可選的封閉黑色空洞移除（例如手臂與身體間被外框圍住的黑洞）
    if fill_holes:
        hole_pixels, _ = _fill_enclosed_black_holes(
            data=data,
            bg_mask=bg_mask,
            boundary=boundary,
            boundary_seen=boundary_seen,
            width=width,
            height=height,
            threshold=threshold,
            use_8=use_8,
        )
        changed_count += hole_pixels

    # 步驟 2：可選的邊緣內縮（Erode），直接移除交界處 N 像素
    current_boundary = boundary
    if erode > 0 and current_boundary:
        for _ in range(erode):
            if not current_boundary:
                break
            eroded_this_round: list[int] = []
            for idx in current_boundary:
                if bg_mask[idx]:
                    continue
                bg_mask[idx] = 1
                off = idx * 4
                data[off] = 0
                data[off + 1] = 0
                data[off + 2] = 0
                data[off + 3] = 0
                changed_count += 1
                eroded_this_round.append(idx)

            next_boundary: list[int] = []
            for idx in eroded_this_round:
                for n_idx in _iter_neighbors_4(idx, width, height):
                    if (
                        not bg_mask[n_idx]
                        and boundary_seen is not None
                        and not boundary_seen[n_idx]
                        and data[n_idx * 4 + 3] > 0
                    ):
                        boundary_seen[n_idx] = 1
                        next_boundary.append(n_idx)
            current_boundary = next_boundary

    # 步驟 3：可選的邊緣去黑邊柔化（Color Decontamination / Defringe）
    if defringe > 0 and current_boundary:
        changed_count += _defringe_boundary(
            data=data,
            bg_mask=bg_mask,
            boundary=current_boundary,
            width=width,
            height=height,
            radius=defringe,
        )

    result = Image.frombytes("RGBA", (width, height), bytes(data))
    return result, changed_count


JPG_EXTENSIONS = {".jpg", ".jpeg"}


def convert_jpg_files_to_png(folder: Path, recursive: bool) -> tuple[int, int]:
    """在流程最一開始將資料夾內所有 .jpg / .jpeg 檔案轉存為同名 .png 檔案。

    Returns:
        (轉換成功數, 轉換失敗數)
    """
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    jpg_files = [
        path
        for path in sorted(iterator)
        if path.is_file() and path.suffix.lower() in JPG_EXTENSIONS
    ]
    if not jpg_files:
        return 0, 0

    print(f"找到 {len(jpg_files)} 個 JPG 圖檔，先轉換為 PNG...")
    converted = 0
    failed = 0
    for index, jpg_path in enumerate(jpg_files, start=1):
        png_path = jpg_path.with_suffix(".png")
        try:
            with Image.open(jpg_path) as img:
                transposed = ImageOps.exif_transpose(img)
                transposed.save(png_path, format="PNG")
            converted += 1
            print(f"[JPG->PNG {index}/{len(jpg_files)}] {jpg_path.name} -> {png_path.name}")
        except Exception as exc:
            failed += 1
            print(
                f"[JPG->PNG {index}/{len(jpg_files)}] 轉換失敗 {jpg_path}: {exc}",
                file=sys.stderr,
            )

    return converted, failed


def collect_png_files(
    folder: Path,
    recursive: bool,
    suffix: str,
    overwrite: bool,
    resize_mode: str | None = None,
) -> list[Path]:
    """收集資料夾內所有待處理的 PNG 檔案，並跳過先前產生的輸出檔。"""
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    raw_files: list[Path] = []
    tab_dirs: set[Path] = set()
    for path in sorted(iterator):
        if not path.is_file():
            continue
        if path.suffix.lower() != ".png":
            continue
        if not overwrite and suffix and path.stem.endswith(suffix):
            continue
        raw_files.append(path)
        if path.name.lower() == "tab.png":
            tab_dirs.add(path.parent)

    if resize_mode == "res320" and tab_dirs:
        return [
            p
            for p in raw_files
            if not (p.name.lower() == "main.png" and p.parent in tab_dirs)
        ]
    return raw_files


RESAMPLE_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
TAB_INNER_SIZE = (74, 74)
TAB_PAD_X = 11
TAB_CANVAS_SIZE = (TAB_INNER_SIZE[0] + TAB_PAD_X * 2, TAB_INNER_SIZE[1])  # 96x74
RES320_INNER_SIZE = (300, 300)
RES320_PAD = 10
RES320_CANVAS_SIZE = (
    RES320_INNER_SIZE[0] + RES320_PAD * 2,
    RES320_INNER_SIZE[1] + RES320_PAD * 2,
)  # 320x320
MAIN_SIZE = (240, 240)


def resize_for_tab(image: Image.Image) -> Image.Image:
    """將圖片縮放為 74x74px，並於左右各加上 11px 透明邊界成為 96x74px。"""
    resized = image.resize(TAB_INNER_SIZE, resample=RESAMPLE_LANCZOS)
    canvas = Image.new("RGBA", TAB_CANVAS_SIZE, (0, 0, 0, 0))
    canvas.paste(resized, (TAB_PAD_X, 0))
    return canvas


def resize_for_320(image: Image.Image) -> Image.Image:
    """將圖片縮放為 300x300px，並於上下左右各加上 10px 透明邊界成為 320x320px。"""
    resized = image.resize(RES320_INNER_SIZE, resample=RESAMPLE_LANCZOS)
    canvas = Image.new("RGBA", RES320_CANVAS_SIZE, (0, 0, 0, 0))
    canvas.paste(resized, (RES320_PAD, RES320_PAD))
    return canvas


def process_folder(
    folder: Path,
    threshold: int = 15,
    connectivity: int = 4,
    seed_mode: str = "corners",
    erode: int = 0,
    defringe: int = 0,
    fill_holes: bool = False,
    resize_mode: str | None = None,
    suffix: str = "_transparent",
    overwrite: bool = False,
    recursive: bool = False,
) -> int:
    """批次處理資料夾內的圖檔（若有 JPG 先轉為 PNG），並將去背結果輸出於原檔案同一資料夾。"""
    if not folder.exists() or not folder.is_dir():
        print(f"錯誤：資料夾不存在或不是有效的資料夾：{folder}", file=sys.stderr)
        return 1

    _, jpg_failed = convert_jpg_files_to_png(folder=folder, recursive=recursive)

    png_files = collect_png_files(
        folder=folder,
        recursive=recursive,
        suffix=suffix,
        overwrite=overwrite,
        resize_mode=resize_mode,
    )

    if not png_files:
        print(f"在 {folder} 中找不到可處理的 PNG 圖檔。")
        return 0 if jpg_failed == 0 else 1

    holes_info = ", fill_holes=True" if fill_holes else ""
    if resize_mode == "res180":
        resize_info = ", resize=180x180"
    elif resize_mode == "res320":
        resize_info = ", resize=320x320(300+10px)"
    else:
        resize_info = ""
    print(
        f"找到 {len(png_files)} 個 PNG 圖檔，開始處理"
        f"（threshold={threshold}, connectivity={connectivity}, seeds={seed_mode}, "
        f"erode={erode}, defringe={defringe}{holes_info}{resize_info}）..."
    )

    failed = 0
    for index, png_path in enumerate(png_files, start=1):
        output_path = (
            png_path
            if overwrite
            else png_path.with_name(f"{png_path.stem}{suffix}.png")
        )
        try:
            with Image.open(png_path) as img:
                orig_size = img.size
                base_result, changed_pixels = flood_fill_black_to_transparent(
                    img,
                    threshold=threshold,
                    connectivity=connectivity,
                    seed_mode=seed_mode,
                    erode=erode,
                    defringe=defringe,
                    fill_holes=fill_holes,
                )

            # 在 with 區塊外存檔，確保原檔控制代碼已關閉（避免 Windows --overwrite 檔案鎖定）
            is_tab = png_path.name.lower() == "tab.png"
            main_output_path: Path | None = None

            if resize_mode == "res180":
                if is_tab:
                    result = resize_for_tab(base_result)
                    size_note = (
                        f", {orig_size[0]}x{orig_size[1]} -> "
                        f"{result.size[0]}x{result.size[1]} (Tab 74x74 + 左右各 11px 透明)"
                    )
                else:
                    result = base_result.resize((180, 180), resample=RESAMPLE_LANCZOS)
                    size_note = (
                        f", {orig_size[0]}x{orig_size[1]} -> "
                        f"{result.size[0]}x{result.size[1]}"
                    )
            elif resize_mode == "res320":
                if is_tab:
                    result = resize_for_tab(base_result)
                    main_img = base_result.resize(MAIN_SIZE, resample=RESAMPLE_LANCZOS)
                    main_output_path = png_path.with_name("Main.png")
                    main_img.save(main_output_path, format="PNG")
                    size_note = (
                        f", {orig_size[0]}x{orig_size[1]} -> "
                        f"{result.size[0]}x{result.size[1]} (Tab 74x74 + 左右各 11px 透明)"
                        f" 並另存 {main_output_path.name} ({MAIN_SIZE[0]}x{MAIN_SIZE[1]})"
                    )
                else:
                    result = resize_for_320(base_result)
                    size_note = (
                        f", {orig_size[0]}x{orig_size[1]} -> "
                        f"{result.size[0]}x{result.size[1]} (300x300 + 四周各 10px 透明)"
                    )
            else:
                result = base_result
                size_note = ""

            result.save(output_path, format="PNG")
            print(
                f"[{index}/{len(png_files)}] {png_path.name} -> {output_path.name}"
                f"（已處理 {changed_pixels:,} 個像素{size_note}）"
            )
        except Exception as exc:
            failed += 1
            print(
                f"[{index}/{len(png_files)}] 處理失敗 {png_path}: {exc}",
                file=sys.stderr,
            )

    succeeded = len(png_files) - failed
    print(f"處理完成：成功 {succeeded} 個，失敗 {failed} 個。")
    return 0 if (failed == 0 and jpg_failed == 0) else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="批次處理資料夾中的 PNG 圖檔，利用 Flood Fill 將黑色背景轉為透明並輸出於同一資料夾。",
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=".",
        type=Path,
        help="要批次處理的資料夾路徑（預設為目前資料夾）",
    )
    parser.add_argument(
        "-t",
        "--threshold",
        type=int,
        default=15,
        help="黑色判定容許值 0~255（預設：15；0 表示僅限純黑 RGB(0,0,0)）",
    )
    parser.add_argument(
        "-c",
        "--connectivity",
        type=int,
        choices=(4, 8),
        default=4,
        help="Flood Fill 連通方向：4（上下左右）或 8（含斜角）（預設：4）",
    )
    parser.add_argument(
        "--seeds",
        choices=("corners", "top-sides", "edges"),
        default="corners",
        help="Flood Fill 起始點位置：corners（四角，預設，避免半身像底邊衣物黑線被滲入）、top-sides（上左右三邊）或 edges（四邊）",
    )
    parser.add_argument(
        "--fill-holes",
        action="store_true",
        help="自動偵測並清除被貼紙外框包圍的封閉黑色空洞（如手臂與臉之間），保留主體內部黑色細節",
    )
    parser.add_argument(
        "--erode",
        type=int,
        default=0,
        help="去背後沿透明邊界往內收縮的像素數（預設：0；建議 1~2 可直接切掉細黑邊）",
    )
    parser.add_argument(
        "--defringe",
        action="store_true",
        help="啟用邊緣去黑邊柔化（Color Decontamination），將交界處灰黑反鋸齒還原為原色半透明",
    )
    parser.add_argument(
        "--defringe-radius",
        type=int,
        default=None,
        help="邊緣去黑邊柔化的處理像素寬度（預設：2；指定大於 0 的值會自動啟用 --defringe）",
    )
    res_group = parser.add_mutually_exclusive_group()
    res_group.add_argument(
        "--res180",
        action="store_true",
        help="去背後將輸出圖片解析度轉換為 180x180px（Tab.png 轉為 74x74px + 左右各 11px 透明 = 96x74px；不可與 --res320 併用）",
    )
    res_group.add_argument(
        "--res320",
        action="store_true",
        help="去背後將輸出圖片縮為 300x300px 並四周各加 10px 透明成為 320x320px（Tab.png 轉為 96x74px 並另產出 240x240px 的 Main.png；不可與 --res180 併用）",
    )
    parser.add_argument(
        "-s",
        "--suffix",
        default="_transparent",
        help="輸出檔名後綴（預設：_transparent，例如 a.png -> a_transparent.png）",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="直接覆蓋原始 PNG 檔案（不使用後綴）",
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="遞迴處理子資料夾內的 PNG 圖檔（仍輸出在各檔案原本的資料夾下）",
    )
    args = parser.parse_args(argv)
    if not 0 <= args.threshold <= 255:
        parser.error("--threshold 必須介於 0 到 255 之間")
    if args.erode < 0:
        parser.error("--erode 不可為負數")
    if args.defringe_radius is not None:
        if args.defringe_radius < 0:
            parser.error("--defringe-radius 不可為負數")
        args.defringe_px = args.defringe_radius
    else:
        args.defringe_px = 2 if args.defringe else 0
    if args.res180:
        args.resize_mode = "res180"
    elif args.res320:
        args.resize_mode = "res320"
    else:
        args.resize_mode = None
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return process_folder(
        folder=args.folder,
        threshold=args.threshold,
        connectivity=args.connectivity,
        seed_mode=args.seeds,
        erode=args.erode,
        defringe=args.defringe_px,
        fill_holes=args.fill_holes,
        resize_mode=args.resize_mode,
        suffix=args.suffix,
        overwrite=args.overwrite,
        recursive=args.recursive,
    )


if __name__ == "__main__":
    raise SystemExit(main())
