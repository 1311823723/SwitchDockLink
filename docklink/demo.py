"""Offline rehearsal with generated geometric artwork, no files or hardware."""

import cv2
import numpy as np

from .vision import Template

NAMES = {"a": "星港飞行", "b": "风谷远行"}
SEQUENCE = [
    ("sel", "01   /   选中图标，只记录候选"),
    ("launch", "02   /   确认启动，显示星港飞行"),
    ("a", "03   /   标题画面，保持状态"),
    ("b", "04   /   另一游戏的标题，自动切换"),
    ("idle", "05   /   检测空闲，清除状态"),
]


def make_demo():
    h, w = 432, 768
    x, y, rw, rh = 228, 146, 312, 140
    frames, templates = {}, []
    for key, text, color, role in [
        ("sel", "01   ORBIT", (228, 201, 65), "selected"),
        ("launch", ">>  START", (242, 242, 242), "launch"),
        ("a", "ORBIT", (229, 207, 54), "title"),
        ("b", "VALLEY", (124, 200, 255), "title"),
        ("idle", "STANDBY", (176, 153, 142), "idle"),
    ]:
        canvas = np.full((h, w, 3), (39, 27, 19), np.uint8)
        canvas[:, :, 0] += (np.arange(w)[None, :] // 16).astype(np.uint8)
        for i in range(0, h, 27):
            for j in range(0, w, 27):
                cv2.circle(canvas, (j, i), 1, (81, 62, 45), -1)
        if key in ("a", "sel"):
            for i in range(3):
                cv2.ellipse(
                    canvas,
                    (384, 216),
                    (274 + i * 35, 105 + i * 8),
                    -25,
                    0,
                    360,
                    (135, 115, 39),
                    1,
                    cv2.LINE_AA,
                )
            cv2.circle(canvas, (588, 93), 12, color, -1, cv2.LINE_AA)
        if key == "b":
            for i in range(4):
                p = np.array([[0, 300], [190, 80], [400, 290], [570, 32], [767, 300]]) + (0, 25 * i)
                cv2.polylines(canvas, [p], False, (93, 111, 188), 2, cv2.LINE_AA)
        cv2.rectangle(canvas, (x, y), (x + rw - 1, y + rh - 1), (42, 31, 24), -1)
        cv2.rectangle(canvas, (x, y), (x + rw - 1, y + rh - 1), color, 2)
        font, scale = cv2.FONT_HERSHEY_DUPLEX, 1.5 if len(text) < 8 else 1.14
        tw = cv2.getTextSize(text, font, scale, 2)[0][0]
        cv2.putText(canvas, text, ((w - tw) // 2, 231), font, scale, color, 2, cv2.LINE_AA)
        cv2.putText(
            canvas,
            "DOCKLINK    /    SIMULATION",
            (28, 44),
            font,
            0.51,
            (216, 207, 193),
            1,
            cv2.LINE_AA,
        )
        frames[key] = canvas
        game = "a" if key == "sel" else (key if key in NAMES else "")
        templates.append(
            Template(
                game, role, canvas[y : y + rh, x : x + rw].copy(), (x / w, y / h, rw / w, rh / h)
            )
        )
    return frames, templates
