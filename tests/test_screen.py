"""Screen seeing and blue teaching circles."""

from src.screen.capture import ScreenSnapshot
from src.screen.describe import looks_like_draw_request, looks_like_screen_request
from src.screen.teach import parse_teaching_reply


def _snapshot() -> ScreenSnapshot:
    return ScreenSnapshot(
        app="HeyClicky",
        title="HeyClicky",
        width=1280,
        height=720,
        image_jpeg=b"jpeg",
        path="latest.jpg",
        page_text="",
        window_rect=(0, 0, 1920, 1080),
        scale=1280 / 1920,
        native_width=1920,
        native_height=1080,
    )


def test_screen_questions_are_detected():
    assert looks_like_screen_request("Can you see my screen?")
    assert looks_like_screen_request("What is this?")
    assert looks_like_draw_request("Teach me where the Working button is")
    assert not looks_like_screen_request("How are you tonight?")


def test_teaching_reply_maps_circles_back_to_the_screen():
    raw = (
        '{"say":"These are the suggestion buttons.",'
        '"circles":[{"x":100,"y":40,"w":80,"h":24,"label":"one"}]}'
    )
    spoken, circles = parse_teaching_reply(raw, _snapshot())
    assert spoken == "These are the suggestion buttons."
    assert len(circles) == 1
    assert circles[0]["x"] == 150
    assert circles[0]["y"] == 60
    assert circles[0]["width"] == 120


def test_teaching_program_is_structured_clicky_marks():
    raw = (
        'say("These are the suggestion buttons.")\n'
        'ring(100, 40, 80, 24, "one")\n'
        'ring(220, 40, 80, 24, "two")'
    )
    spoken, circles = parse_teaching_reply(raw, _snapshot())
    assert spoken == "These are the suggestion buttons."
    assert [mark["do"] for mark in circles] == ["ring", "ring"]
    assert circles[0]["x"] == 150
    assert circles[1]["label"] == "two"


def test_native_pixel_rings_are_kept_on_the_screen():
    raw = 'say("The task row.")\nring(1312, 158, 200, 40, "task")'
    _spoken, circles = parse_teaching_reply(raw, _snapshot())
    assert circles[0]["x"] == 1312
    assert circles[0]["y"] == 158
    assert circles[0]["width"] == 200


def test_sketch_box_and_circle_follow_the_watched_stroke_order():
    from src.screen.sketch import box_strokes, circle_stroke

    strokes = box_strokes(10, 20, 80, 40, "box")
    assert len(strokes) == 1
    box = strokes[0]
    assert box[0][0] == 10
    assert box[0][1] == 20
    assert box[-1][0] > 10
    assert max(point[0] for point in box) >= 90
    assert max(point[1] for point in box) >= 60
    circle = circle_stroke(50, 50, 20, 20, "circle")
    assert len(circle) >= 28
    assert abs(circle[-1][0] - circle[0][0]) > 1 or abs(circle[-1][1] - circle[0][1]) > 1
    from src.screen.sketch import arrow_strokes, triangle_strokes

    arrow = arrow_strokes(10, 40, 90, 40, "arrow")
    assert len(arrow) == 3
    assert arrow[0][0][0] < arrow[0][-1][0]
    assert arrow[1][0][1] <= arrow[0][-1][1]
    assert arrow[2][0][1] >= arrow[0][-1][1]
    triangle = triangle_strokes(10, 10, 60, 50, "tri")
    assert len(triangle) == 3


def test_illustrate_starts_a_draw_turn():
    assert looks_like_draw_request("Please illustrate the shapes")
    assert looks_like_draw_request("Can you make a to do a live on my screen?")
    assert looks_like_draw_request("Can you draw on my screen?")


def test_card_outline_uses_clicky_rounded_corners():
    from src.screen.overlay import _round_rect_points

    pts = _round_rect_points(0, 0, 100, 60, 10)
    assert len(pts) == 28
    assert pts[0][1] == 0
    assert pts[6][0] == 100


def test_todo_card_uses_clicky_lesson_window():
    from src.screen.lesson_card import BOARD, CARD_DRAW_SECONDS, FADE_SECONDS, layout_lesson_card

    card = layout_lesson_card(
        {
            "do": "card",
            "x": 360,
            "y": 140,
            "width": 420,
            "height": 220,
            "title": "Tomorrow's to-do list",
            "bullets": ["I'll go to town tomorrow.", "I'll work on some projects tomorrow."],
        }
    )
    assert card["lesson"] is True
    assert card["board"] == "grid"
    assert card["paper"] == BOARD
    assert card["window_title"] == "tomorrow's to-do list"
    assert card["header"] > 20
    assert card["y"] < 140
    assert CARD_DRAW_SECONDS <= 0.4
    assert FADE_SECONDS <= 0.5


def test_lesson_card_writes_lines_in_order():
    from src.screen.lesson_card import card_motion, card_motion_seconds, layout_lesson_card, write_seconds

    card = layout_lesson_card(
        {
            "do": "card",
            "x": 80,
            "y": 160,
            "title": "Tomorrow's to-do list",
            "bullets": ["Go to town", "Work on some projects"],
        }
    )
    early = card_motion(card, 0.1)
    assert early["window"] < 1
    assert early["title"] == 0
    mid = card_motion(card, 0.32 + write_seconds(card["title"]) * 0.5)
    assert mid["title"] > 0.4
    assert mid["items"][0]["text"] == 0
    later = card_motion(
        card,
        0.32 + write_seconds(card["title"]) + 0.35 + write_seconds("Go to town") * 0.4,
    )
    assert later["items"][0]["check"] == 1
    assert 0 < later["items"][0]["text"] < 1
    assert later["items"][1]["text"] == 0
    assert later["pen"] is not None
    assert card_motion_seconds(card) > 2.0
    done = card_motion(card, card_motion_seconds(card) + 0.1)
    assert done["done"] is True
    assert done["items"][1]["text"] == 1


def test_even_outline_keeps_clicky_pen_width():
    from src.screen.layered_canvas import _even_outline

    outline = _even_outline([(0.0, 10.0), (40.0, 10.0)], 2.0)
    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    assert min(ys) <= 8.05
    assert max(ys) >= 11.95
    assert min(xs) <= -1.9
    assert max(xs) >= 41.9


def test_box_uses_clicky_hand_segments():
    from src.screen.sketch import box_strokes

    box = box_strokes(10, 20, 80, 40, "box")[0]
    top = [point for point in box if point[1] < 28 and 10 <= point[0] <= 90]
    assert top
    assert any(abs(point[1] - 20) > 0.05 for point in top)
    assert box[0] == (10, 20)


def test_visual_teaching_engines_reuse_existing_paths():
    from src.screen.visual_teaching.drawing_engine import DrawingEngine
    from src.screen.visual_teaching.handwriting import HandwritingEngine
    from src.screen.visual_teaching.stroke_animation import StrokeAnimationEngine
    from src.screen.visual_teaching.visual_intelligence import VisualIntelligenceEngine

    letters = HandwritingEngine().strokes("Pose", 10, 20, 24)
    assert len(letters) >= 4
    assert all(len(stroke) >= 2 for stroke in letters)
    assert max(len(stroke) for stroke in letters) >= 8
    path = DrawingEngine().strokes(
        {"do": "path", "points": [[0, 0], [20, 10], [40, 0], [60, 16]]},
        0,
    )
    assert path and len(path[0]) > 4
    anim = StrokeAnimationEngine()
    duration = anim.duration(path[0])
    assert 0.04 <= duration <= 0.48
    assert anim.lift_seconds((0, 0), (40, 0)) <= 0.08
    early = anim.prefix(path[0], duration * 0.2, duration)
    late = anim.prefix(path[0], duration * 0.8, duration)
    assert len(early) < len(late)
    raw = 'say("Look.")\ncircle(10, 10, 40, 40, "head")\nboard(80, 40, 200, 160, "Pose")\npath(100, 80, 140, 120, 180, 90)'
    marks = VisualIntelligenceEngine().extra_marks(raw, _snapshot())
    assert [mark["do"] for mark in marks] == ["board", "path"]
    assert marks[1]["points"][0][0] == 150
    equation = HandwritingEngine().strokes("a^2 + b^2 = c^2", 10, 40, 24)
    assert len(equation) >= 8
    written = VisualIntelligenceEngine().extra_marks(
        'erase()\nboard(80, 40, 200, 160, "Pythagoras")\nwrite(100, 180, "a^2 + b^2 = c^2")',
        _snapshot(),
    )
    assert [mark["do"] for mark in written] == ["erase", "board", "write"]
    pose_marks = VisualIntelligenceEngine().complete(
        "Look at my wallpaper and sketch a similar pose on the lesson board",
        [{"do": "path", "points": [[100, 80], [140, 120]], "layer": "board"}],
        _snapshot(),
    )
    assert any(mark.get("do") == "path" and mark.get("points") == [[100, 80], [140, 120]] for mark in pose_marks)


def test_clicky_screen_pen_timing_stays_in_range():
    from src.screen.draw_timing import ring_duration, sequential_advance

    duration = ring_duration(80, 24)
    assert 0.3 <= duration <= 1.4
    assert sequential_advance(duration) == duration + 0.03


def test_point_is_a_ring_not_an_arrow():
    from src.screen.sketch import mark_strokes

    strokes = mark_strokes({"do": "point", "x": 40, "y": 50, "radius": 16}, 0)
    assert len(strokes) == 1
    ring = strokes[0]
    assert len(ring) >= 28
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    assert min(xs) < 40 < max(xs)
    assert min(ys) < 50 < max(ys)


def test_card_is_not_expanded_into_sketch_circles():
    from src.screen.sketch import mark_strokes
    from src.screen.teach import parse_teaching_reply

    assert mark_strokes({"do": "card", "x": 10, "y": 10, "width": 200, "height": 120}, 0) == []
    raw = 'say("Here is the list.")\npaper(80, 90, 240, 140, "Tomorrow\'s to-do list")\npoint(120, 160, "town")'
    spoken, marks = parse_teaching_reply(raw, _snapshot())
    assert spoken == "Here is the list."
    assert [mark["do"] for mark in marks] == ["point", "card"]
    assert marks[1]["title"] == "Tomorrow's to-do list"
    from src.screen.teach import _fold_todo_marks

    folded = _fold_todo_marks(
        "sketch a to-do list",
        [
            {"do": "card", "title": "Tomorrow's to-do list", "x": 40, "y": 40, "width": 280, "height": 160},
            {"do": "box", "label": "I'll go to town tomorrow.", "x": 50, "y": 80, "width": 200, "height": 30},
        ],
    )
    assert folded[0]["do"] == "card"
    assert folded[0]["bullets"] == ["I'll go to town tomorrow."]
    assert all(mark["do"] != "box" for mark in folded)


def test_capture_long_side_clamps_to_1280():
    from src.screen.capture import target_size

    width, height, scale = target_size(1920, 1080)
    assert width == 1280
    assert height == 720
    assert abs(scale - 1280 / 1920) < 1e-6
    portrait_w, portrait_h, _scale = target_size(1080, 1920)
    assert portrait_h == 1280
    assert portrait_w == 720


def test_real_cursor_waits_for_takeover_yes():
    from src.screen.mouse import cursor_position, move_mouse
    from src.screen.takeover import end_takeover, offer_takeover, takeover_accepted

    end_takeover()
    before = cursor_position()
    message = move_mouse(before[0] + 40, before[1] + 40)
    after = cursor_position()
    assert not takeover_accepted()
    assert "take over" in message.lower() or "yes" in message.lower()
    assert after == before
    end_takeover()
    assert "yes" in offer_takeover("control my cursor").lower()
    end_takeover()
