import random
import json
import math
import os
import sys
import threading
import urllib.request
from array import array
from datetime import date
import pygame

try:
    import certifi  # HTTPS certificates, needed on Android
    import ssl
    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CONTEXT = None

ANDROID = "ANDROID_ARGUMENT" in os.environ

# ------------------------------------------------------------
# Gem Pop - a small match-3 game made with Pygame
# Controls: click Play, then click two neighbouring gems to swap.
# Or swipe a gem. ESC (or the Android Back button) returns to the menu.
# ------------------------------------------------------------

pygame.mixer.pre_init(44100, -16, 1, 512)
os.environ.setdefault("SDL_IOS_ORIENTATIONS", "LandscapeLeft LandscapeRight")
pygame.init()
WIDTH, HEIGHT = 900, 720
# On a phone, SCALED stretches the 900x720 game to fit and converts taps to match.
FLAGS = pygame.SCALED | pygame.FULLSCREEN if ANDROID else 0
SCREEN = pygame.display.set_mode((WIDTH, HEIGHT), FLAGS)
pygame.key.stop_text_input()  # no keyboard until a name is needed
pygame.display.set_caption("Gem Pop - Match 3")
CANVAS = pygame.Surface((WIDTH, HEIGHT))  # drawn here, then shaken onto SCREEN
CLOCK = pygame.time.Clock()



def load_font(size, bold=False):
    """pygame's built-in font: phones have no Arial."""
    font = pygame.font.Font(None, round(size * 1.3))
    font.set_bold(bold)
    return font


FONT = load_font(24, True)
SMALL = load_font(17)
BIG = load_font(58, True)
TITLE = load_font(72, True)

BG = (18, 20, 42)
PANEL = (31, 35, 68)
WHITE = (245, 247, 255)
MUTED = (170, 180, 210)
COLORS = [
    (255, 82, 112),   # pink/red
    (255, 176, 64),   # orange
    (255, 225, 92),   # yellow
    (70, 218, 151),   # green
    (75, 170, 255),   # blue
    (177, 112, 255),  # purple
]
GRID = 8
CELL = 64
BOARD_X = (WIDTH - GRID * CELL) // 2
BOARD_Y = 145
RADIUS = 23

# Animation timings are in frames (60 frames = 1 second).
SWAP_FRAMES = 10
CLEAR_PAUSE = 8          # beat between gems popping and gems falling
FALL_BASE_FRAMES = 14
FALL_FRAMES_PER_CELL = 4
# Screen shake: (strength in pixels, length in frames)
MATCH_SHAKE = (5, 12)
BOMB_SHAKE = (16, 34)

# Luck dice: every combo (2+ cascades) rolls a six-sided die.
LUCKY_ROLL = 4        # this number or higher is lucky
LUCKY_MOVES = 3       # how many moves the luck lasts
LUCKY_CHANCE = 0.25   # chance a new gem copies the colour next to it
PRAISE = ["SWEET!", "TASTY!", "AMAZING!", "INCREDIBLE!", "UNSTOPPABLE!"]

# Special types:
# "row" = clears its whole row; "column" = clears its whole column
# "bomb" = clears a 3x3 area; "rainbow" = clears every gem of one colour
SPECIAL_NAMES = {
    "row": "ROW BLAST",
    "column": "COLUMN BLAST",
    "bomb": "POP BOMB",
    "rainbow": "RAINBOW",
}
SPECIAL_COLORS = {
    "row": (255, 235, 120),
    "column": (120, 235, 255),
    "bomb": (255, 150, 220),
    "rainbow": (245, 245, 255),
}


def draw_text(surface, text, font, color, center):
    image = font.render(text, True, color)
    surface.blit(image, image.get_rect(center=center))


def make_tone(freq, length=0.12, volume=0.25):
    """Build a short chime in code, so the game needs no sound files."""
    try:
        rate, _, channels = pygame.mixer.get_init()
        samples = array("h")
        total = int(rate * length)
        for i in range(total):
            wave = math.sin(math.tau * freq * i / rate)
            value = int(32767 * volume * wave * (1 - i / total) ** 2)
            samples.extend([value] * channels)
        return pygame.mixer.Sound(buffer=samples.tobytes())
    except (pygame.error, TypeError, ValueError):
        return None  # no audio device: play silently


# One note per combo level, climbing higher each time.
NOTES = [make_tone(f) for f in (523, 659, 784, 988, 1175, 1319, 1568)]
BOOM = make_tone(90, 0.4, 0.5)


def play(sound):
    if sound:
        sound.play()


# Saved next to the game, so scores survive closing it.
# On Android, ANDROID_PRIVATE is the app's own storage, which survives updates.
SCORES_DIR = os.environ.get("ANDROID_PRIVATE") or os.path.dirname(os.path.abspath(__file__))
SCORES_FILE = os.path.join(SCORES_DIR, "gem_pop_scores.json")
MAX_SCORES = 10
# Where the online leaderboard runs. Change this to your server's address.
SERVER_URL = os.environ.get("GEMPOP_SERVER", "http://localhost:8000")
SCORES_BUTTON = pygame.Rect(WIDTH // 2 - 115, 510, 230, 60)
BACK_BUTTON = pygame.Rect(WIDTH // 2 - 90, 630, 180, 56)
# Name entry sits near the top so the on-screen keyboard does not hide it.
NAME_BOX = pygame.Rect(WIDTH // 2 - 200, 150, 400, 54)
POST_BUTTON = pygame.Rect(WIDTH // 2 - 250, 225, 240, 56)
KEEP_BUTTON = pygame.Rect(WIDTH // 2 + 10, 225, 240, 56)
AGAIN_BUTTON = pygame.Rect(WIDTH // 2 - 250, 430, 240, 60)
MENU_BUTTON = pygame.Rect(WIDTH // 2 + 10, 430, 240, 60)
SWIPE_DISTANCE = CELL // 3


def parse_scores(data):
    """Check and tidy a list of scores from the file or the server."""
    scores = [
        {
            "name": "".join(ch for ch in str(e.get("name", "Player")) if ch.isprintable())[:12],
            "score": int(e["score"]),
            "combo": int(e["combo"]),
            "date": "".join(ch for ch in str(e["date"]) if ch.isprintable())[:10],
        }
        for e in data
    ]
    return sorted(scores, key=lambda e: e["score"], reverse=True)[:MAX_SCORES]


def load_scores():
    """Return this device's scores. A missing or damaged file gives none."""
    try:
        with open(SCORES_FILE, encoding="utf-8") as f:
            return parse_scores(json.load(f))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def save_score(score, combo, name="Player"):
    """Add a finished game. Returns True if it is a new best."""
    scores = load_scores()
    new_best = score > 0 and (not scores or score > scores[0]["score"])
    scores.append({"name": name, "score": score, "combo": combo,
                   "date": date.today().strftime("%d/%m/%Y")})
    scores.sort(key=lambda e: e["score"], reverse=True)
    try:
        with open(SCORES_FILE, "w", encoding="utf-8") as f:
            json.dump(scores[:MAX_SCORES], f)
    except OSError:
        pass  # the folder is read-only: keep playing without saving
    return new_best


class OnlineBoard:
    """Talks to the server in the background so the game never freezes."""

    def __init__(self):
        self.scores = None  # None = loading, False = offline, list = loaded

    def request(self, entry=None):
        data = json.dumps(entry).encode() if entry else None
        req = urllib.request.Request(SERVER_URL.rstrip("/") + "/scores", data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5, context=SSL_CONTEXT) as response:
            return json.loads(response.read(20000))

    def fetch(self):
        try:
            self.scores = parse_scores(self.request())
        except Exception:  # any network or data problem means offline
            self.scores = False

    def submit(self, name, score, combo):
        try:
            self.request({"name": name, "score": score, "combo": combo})
        except Exception:
            pass  # the score is still saved on this computer

    def start(self, job, *args):
        thread = threading.Thread(target=job, args=args, daemon=True)
        thread.start()
        return thread

    def refresh(self):
        self.scores = None
        self.start(self.fetch)


def make_board():
    board = [[random.randrange(len(COLORS)) for _ in range(GRID)] for _ in range(GRID)]
    # Start without automatic matches.
    while find_matches(board):
        for r in range(GRID):
            for c in range(GRID):
                board[r][c] = random.randrange(len(COLORS))
    return board


def find_matches(board):
    found = set()
    # Horizontal runs
    for r in range(GRID):
        c = 0
        while c < GRID:
            end = c + 1
            while end < GRID and board[r][end] is not None and board[r][end] == board[r][c]:
                end += 1
            if board[r][c] is not None and end - c >= 3:
                for x in range(c, end):
                    found.add((r, x))
            c = end
    # Vertical runs
    for c in range(GRID):
        r = 0
        while r < GRID:
            end = r + 1
            while end < GRID and board[end][c] is not None and board[end][c] == board[r][c]:
                end += 1
            if board[r][c] is not None and end - r >= 3:
                for y in range(r, end):
                    found.add((y, c))
            r = end
    return found


def match_runs(board):
    """Return horizontal and vertical runs, used to create special gems."""
    runs = []
    for r in range(GRID):
        c = 0
        while c < GRID:
            end = c + 1
            while end < GRID and board[r][end] is not None and board[r][end] == board[r][c]:
                end += 1
            if board[r][c] is not None and end - c >= 3:
                runs.append(("h", [(r, x) for x in range(c, end)]))
            c = end
    for c in range(GRID):
        r = 0
        while r < GRID:
            end = r + 1
            while end < GRID and board[end][c] is not None and board[end][c] == board[r][c]:
                end += 1
            if board[r][c] is not None and end - r >= 3:
                runs.append(("v", [(y, c) for y in range(r, end)]))
            r = end
    return runs


def board_has_moves(board):
    for r in range(GRID):
        for c in range(GRID):
            for dr, dc in ((1, 0), (0, 1)):
                nr, nc = r + dr, c + dc
                if nr >= GRID or nc >= GRID:
                    continue
                board[r][c], board[nr][nc] = board[nr][nc], board[r][c]
                good = bool(find_matches(board))
                board[r][c], board[nr][nc] = board[nr][nc], board[r][c]
                if good:
                    return True
    return False


class Particle:
    def __init__(self, x, y, color):
        self.x, self.y = x, y
        angle = random.random() * math.tau
        speed = random.uniform(1.4, 5.0)
        self.vx, self.vy = math.cos(angle) * speed, math.sin(angle) * speed
        self.life = random.randint(22, 38)
        self.max_life = self.life
        self.radius = random.randint(3, 7)
        self.color = color

    def update(self):
        self.x += self.vx
        self.y += self.vy
        self.vy += 0.10
        self.vx *= 0.985
        self.life -= 1

    def draw(self, surface):
        if self.life > 0:
            radius = max(1, int(self.radius * self.life / self.max_life))
            pygame.draw.circle(surface, self.color, (int(self.x), int(self.y)), radius)


class Game:
    def __init__(self):
        self.state = "menu"
        self.online = OnlineBoard()
        self.player_name = ""
        self.press_pos = None  # where the current touch or click began
        self.reset()

    def reset(self):
        self.board = make_board()
        self.specials = {}  # (row, col): special type
        self.selected = None
        self.score = 0
        self.moves = 30
        self.particles = []
        self.popups = []
        self.message = "Match gems to score!"
        self.message_timer = 100
        self.anims = {}  # (row, col): [dx, dy, frames elapsed, total frames]
        self.turn = None  # the move currently being animated
        self.shake_strength = self.shake_frames = self.shake_length = 0
        self.combo = self.combo_timer = self.best_combo = 0
        self.shown_score = 0
        self.praise = None  # [text, frames left, colour]
        self.flash = 0
        self.lucky_moves = 0
        self.die = 1
        self.dice_timer = 0
        self.new_best = False
        self.naming = False  # typing a name after a game

    def cell_center(self, r, c):
        return BOARD_X + c * CELL + CELL // 2, BOARD_Y + r * CELL + CELL // 2

    def add_burst(self, r, c, color):
        x, y = self.cell_center(r, c)
        for _ in range(13 + 4 * min(self.combo, 6)):
            self.particles.append(Particle(x, y, color))
        self.popups.append([x, y, 34, f"+{10 * max(1, self.combo)}", color])

    # ----- animation helpers -----
    def animate(self, pos, dx, dy, frames):
        """Start a gem at an offset from its cell and ease it into place."""
        self.anims[pos] = [dx, dy, 0, frames]

    def offset(self, pos):
        if pos not in self.anims:
            return 0, 0
        dx, dy, t, total = self.anims[pos]
        p = t / total
        # Ease in-out: speeds up like a fall, then slows as it lands.
        eased = 4 * p ** 3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2
        return dx * (1 - eased), dy * (1 - eased)

    def shake(self, strength, length):
        current = 0
        if self.shake_frames:
            current = self.shake_strength * self.shake_frames / self.shake_length
        if strength >= current:  # a small shake never cuts a big one short
            self.shake_strength = strength
            self.shake_frames = self.shake_length = length

    def shake_offset(self):
        if not self.shake_frames:
            return 0, 0
        amount = max(1, round(self.shake_strength * self.shake_frames / self.shake_length))
        return random.randint(-amount, amount), random.randint(-amount, amount)

    def special_effect(self, pos, kind, target_color=None):
        r, c = pos
        affected = set()
        if kind == "row":
            affected.update((r, x) for x in range(GRID))
        elif kind == "column":
            affected.update((y, c) for y in range(GRID))
        elif kind == "bomb":
            for y in range(max(0, r - 1), min(GRID, r + 2)):
                for x in range(max(0, c - 1), min(GRID, c + 2)):
                    affected.add((y, x))
        elif kind == "rainbow":
            if target_color is None:
                target_color = self.board[r][c]
            affected.update(
                (y, x) for y in range(GRID) for x in range(GRID)
                if self.board[y][x] == target_color
            )
        return affected

    def clear_gems(self, cells, keep=None, swapped=None):
        """Pop the given cells, setting off any special gems caught in them.

        keep is a cell holding a newly made special, which must survive.
        swapped is (position, target colour) for a special the player swapped.
        """
        matches = set(cells)
        activated = set()
        bomb_went_off = False
        if swapped:
            pos, target = swapped
            kind = self.specials[pos]
            matches |= self.special_effect(pos, kind, target)
            matches.add(pos)  # the special is used up
            activated.add(pos)
            bomb_went_off = kind == "bomb"
        matches.discard(keep)

        queue = list(matches)
        while queue:
            pos = queue.pop()
            if pos in activated:
                continue
            activated.add(pos)
            kind = self.specials.get(pos)
            if not kind:
                continue
            bomb_went_off = bomb_went_off or kind == "bomb"
            target = None
            if kind == "rainbow":
                # Pick the most common colour currently on the board.
                counts = [sum(row.count(i) for row in self.board) for i in range(len(COLORS))]
                target = max(range(len(COLORS)), key=lambda i: counts[i])
            for p in self.special_effect(pos, kind, target):
                if p != keep and p not in matches:
                    matches.add(p)
                    queue.append(p)

        for r, c in matches:
            self.add_burst(r, c, COLORS[self.board[r][c]])
            self.score += 10 * max(1, self.combo)
            self.specials.pop((r, c), None)
            self.board[r][c] = None
        if bomb_went_off:
            self.shake(*BOMB_SHAKE)
            play(BOOM)
            self.flash = 80
        else:
            strength, length = MATCH_SHAKE
            self.shake(strength + min(self.combo, 6), length)
        play(NOTES[min(max(self.combo, 1), len(NOTES)) - 1])

    def drop_gems(self):
        """Apply gravity, refill from above, and animate every gem that moved."""
        for c in range(GRID):
            survivors = [
                (r, self.board[r][c], self.specials.pop((r, c), None))
                for r in range(GRID) if self.board[r][c] is not None
            ]
            gap = GRID - len(survivors)
            # New gems start stacked just above the board.
            colors = [random.randrange(len(COLORS)) for _ in range(gap)]
            # Lucky: some new gems copy a neighbour. Stops at combo 5 so
            # that a lucky streak cannot cascade forever.
            if self.lucky_moves and self.combo < 5:
                below = survivors[0][1] if survivors else None
                for r in range(gap - 1, -1, -1):
                    left = self.board[r][c - 1] if c else None
                    near = [v for v in (below, left) if v is not None]
                    if near and random.random() < LUCKY_CHANCE:
                        colors[r] = random.choice(near)
                    below = colors[r]
            new = [(r - gap, colors[r], None) for r in range(gap)]
            for row, (old_row, value, special) in enumerate(new + survivors):
                self.board[row][c] = value
                if special:
                    self.specials[(row, c)] = special
                distance = row - old_row
                if distance:
                    frames = FALL_BASE_FRAMES + FALL_FRAMES_PER_CELL * distance
                    self.animate((row, c), 0, -distance * CELL, frames)

    def find_new_special(self, preferred):
        """Return (cell, type) for the special this match earns, or None."""
        runs = match_runs(self.board)

        def pick(cells):
            free = [p for p in cells if p not in self.specials]
            if preferred in free:
                return preferred
            return free[len(free) // 2] if free else None

        for _, run in runs:
            if len(run) >= 5 and pick(run):
                return pick(run), "rainbow"
        for d1, h in runs:
            for d2, v in runs:
                if d1 == "h" and d2 == "v":
                    cell = pick(sorted(set(h) & set(v)))
                    if cell:
                        return cell, "bomb"
        for direction, run in runs:
            if len(run) == 4 and pick(run):
                return pick(run), "row" if direction == "h" else "column"
        return None

    def swap_cells(self, a, b):
        ar, ac = a
        br, bc = b
        self.board[ar][ac], self.board[br][bc] = self.board[br][bc], self.board[ar][ac]
        sa, sb = self.specials.pop(a, None), self.specials.pop(b, None)
        if sa:
            self.specials[b] = sa
        if sb:
            self.specials[a] = sb
        # Each gem starts where it came from and slides into its new cell.
        dx, dy = (bc - ac) * CELL, (br - ar) * CELL
        self.animate(a, dx, dy, SWAP_FRAMES)
        self.animate(b, -dx, -dy, SWAP_FRAMES)

    def finish_name(self, upload=True):
        name = self.player_name.strip()
        save_score(self.score, self.best_combo, name or "Player")
        if upload and name:
            self.online.start(self.online.submit, name, self.score, self.best_combo)
        self.naming = False
        pygame.key.stop_text_input()

    def type_name(self, event):
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.finish_name()
        elif event.key in (pygame.K_ESCAPE, pygame.K_AC_BACK):
            self.finish_name(upload=False)
        elif event.key == pygame.K_BACKSPACE:
            self.player_name = self.player_name[:-1]

    def add_text(self, text):
        text = "".join(ch for ch in text if ch.isprintable())
        self.player_name = (self.player_name + text)[:12]

    def add_combo(self):
        self.combo += 1
        self.best_combo = max(self.best_combo, self.combo)
        self.combo_timer = 150
        if self.combo >= 2:
            text = PRAISE[min(self.combo - 2, len(PRAISE) - 1)]
            color = COLORS[self.combo % len(COLORS)]
            self.praise = [f"{text}  x{self.combo}", 55, color]
        if self.combo >= 3:
            self.flash = max(self.flash, 55)
            for _ in range(25 * min(self.combo, 6)):  # confetti
                x = random.randrange(BOARD_X, BOARD_X + GRID * CELL)
                self.particles.append(Particle(x, BOARD_Y, random.choice(COLORS)))

    def roll_dice(self):
        self.die = random.randint(1, 6)
        self.dice_timer = 120
        if self.die >= LUCKY_ROLL:
            self.lucky_moves = LUCKY_MOVES

    def draw_combo_bar(self):
        if not self.combo_timer or self.combo < 1:
            return
        level = min(self.combo, 7)
        fade = min(1, self.combo_timer / 60)  # drains away at the end
        width = 28 + level * 8
        height = int((50 + level * 52) * fade)
        shake = (level - 1) * 2
        x = 800 + random.randint(-shake, shake)
        bottom = 600 + random.randint(-shake, shake)
        color = COLORS[level % len(COLORS)]
        rect = pygame.Rect(x - width // 2, bottom - height, width, height)
        pygame.draw.rect(CANVAS, color, rect, border_radius=10)
        pygame.draw.rect(CANVAS, WHITE, rect, 3, border_radius=10)
        draw_text(CANVAS, f"x{self.combo}", BIG, color, (x, rect.top - 36))
        draw_text(CANVAS, "COMBO", FONT, WHITE, (800, 635))

    def draw_dice(self):
        if self.dice_timer:
            rolling = self.dice_timer > 80
            face = random.randint(1, 6) if rolling else self.die
            x, y = 93, 330
            pygame.draw.rect(CANVAS, WHITE, (x - 40, y - 40, 80, 80), border_radius=14)
            spots = {1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8],
                     5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8]}
            for spot in spots[face]:
                pos = (x + (spot % 3 - 1) * 22, y + (spot // 3 - 1) * 22)
                pygame.draw.circle(CANVAS, BG, pos, 8)
            if rolling:
                text, color = "Rolling...", WHITE
            elif self.die >= LUCKY_ROLL:
                text, color = "LUCKY!", (255, 225, 92)
            else:
                text, color = "No luck", MUTED
            draw_text(CANVAS, text, FONT, color, (x, y + 70))
        if self.lucky_moves:
            draw_text(CANVAS, f"Lucky moves: {self.lucky_moves}", SMALL, (255, 225, 92), (93, 440))

    def draw_praise(self):
        if self.praise:
            text, life, color = self.praise
            # Pops in oversized, then settles.
            scale = 1 + max(0, life - 43) / 20
            image = pygame.transform.rotozoom(BIG.render(text, True, color), 0, scale * 0.8)
            shadow = pygame.transform.rotozoom(BIG.render(text, True, BG), 0, scale * 0.8)
            center = (WIDTH // 2, BOARD_Y + GRID * CELL // 2)
            CANVAS.blit(shadow, shadow.get_rect(center=(center[0] + 4, center[1] + 4)))
            CANVAS.blit(image, image.get_rect(center=center))

    def swap(self, a, b):
        if self.turn is None:
            self.turn = self.play_turn(a, b)

    def play_turn(self, a, b):
        """One move, step by step. Each yield waits for one frame."""
        def settle(extra=0):
            while self.anims:
                yield
            for _ in range(extra):
                yield

        self.swap_cells(a, b)
        yield from settle()

        special = next((p for p in (a, b) if p in self.specials), None)
        if not special and not find_matches(self.board):
            self.swap_cells(a, b)  # invalid move: slide back
            yield from settle()
            return

        self.moves -= 1
        self.combo = 0
        if special:
            other = b if special == a else a
            target = self.board[other[0]][other[1]]
            self.add_combo()
            self.clear_gems(set(), swapped=(special, target))
            yield from settle(CLEAR_PAUSE)
            self.drop_gems()
            yield from settle()

        preferred = b
        while find_matches(self.board):
            self.message = "Nice match!"
            self.message_timer = 55
            matches = find_matches(self.board)
            created = self.find_new_special(preferred)
            keep = None
            if created:
                keep, kind = created
                self.specials[keep] = kind
                if kind == "rainbow":
                    self.board[keep[0]][keep[1]] = random.randrange(len(COLORS))
            self.add_combo()
            self.clear_gems(matches, keep=keep)
            yield from settle(CLEAR_PAUSE)
            self.drop_gems()
            yield from settle()
            preferred = None

        if self.lucky_moves:
            self.lucky_moves -= 1
        if self.combo >= 2:
            self.roll_dice()

        if self.moves <= 0:
            yield from settle(90)  # let the last effects be seen
            best = load_scores()
            self.new_best = self.score > 0 and (not best or self.score > best[0]["score"])
            self.naming = True
            self.state = "over"
            pygame.key.start_text_input()
        elif not self.specials and not board_has_moves(self.board):
            self.board = make_board()
            self.message = "Fresh board!"
            self.message_timer = 70

    def draw_gem(self, r, c):
        value = self.board[r][c]
        if value is None:
            return
        x, y = self.cell_center(r, c)
        dx, dy = self.offset((r, c))
        x, y = round(x + dx), round(y + dy)
        color = COLORS[value]
        pygame.draw.circle(CANVAS, (8, 10, 25), (x + 2, y + 4), RADIUS + 2)
        pygame.draw.circle(CANVAS, color, (x, y), RADIUS)
        pygame.draw.circle(CANVAS, tuple(min(255, v + 48) for v in color), (x - 7, y - 8), 7)
        pygame.draw.circle(CANVAS, tuple(max(0, v - 45) for v in color), (x, y), RADIUS, 3)

        kind = self.specials.get((r, c))
        if kind == "row":
            pygame.draw.line(CANVAS, WHITE, (x - 15, y), (x + 15, y), 4)
            pygame.draw.line(CANVAS, WHITE, (x - 15, y - 5), (x + 15, y - 5), 2)
        elif kind == "column":
            pygame.draw.line(CANVAS, WHITE, (x, y - 15), (x, y + 15), 4)
            pygame.draw.line(CANVAS, WHITE, (x - 5, y - 15), (x - 5, y + 15), 2)
        elif kind == "bomb":
            pygame.draw.circle(CANVAS, WHITE, (x, y), 11, 3)
            pygame.draw.circle(CANVAS, WHITE, (x + 8, y - 11), 4)
        elif kind == "rainbow":
            pygame.draw.circle(CANVAS, WHITE, (x, y), 15, 4)
            star = []
            for i in range(10):
                angle = i * math.pi / 5 - math.pi / 2
                size = 9 if i % 2 == 0 else 4
                star.append((x + size * math.cos(angle), y + size * math.sin(angle)))
            pygame.draw.polygon(CANVAS, WHITE, star)

    def draw_board(self):
        board_rect = pygame.Rect(BOARD_X - 8, BOARD_Y - 8, GRID * CELL + 16, GRID * CELL + 16)
        pygame.draw.rect(CANVAS, PANEL, board_rect, border_radius=18)
        for r in range(GRID):
            for c in range(GRID):
                rect = pygame.Rect(BOARD_X + c * CELL + 2, BOARD_Y + r * CELL + 2, CELL - 4, CELL - 4)
                pygame.draw.rect(CANVAS, (42, 47, 82), rect, border_radius=12)
        # Gems are drawn after all tiles so moving ones stay on top, and are
        # clipped so that new gems slide in from the top edge of the board.
        CANVAS.set_clip(board_rect)
        for r in range(GRID):
            for c in range(GRID):
                self.draw_gem(r, c)
        CANVAS.set_clip(None)
        if self.selected:
            r, c = self.selected
            x, y = self.cell_center(r, c)
            pygame.draw.circle(CANVAS, WHITE, (x, y), RADIUS + 5, 3)

    def draw_menu(self):
        CANVAS.fill(BG)
        draw_text(CANVAS, "GEM POP", TITLE, (255, 215, 100), (WIDTH // 2, 180))
        draw_text(CANVAS, "A tiny, shiny match-3 game", FONT, MUTED, (WIDTH // 2, 245))
        # Decorative gems
        for i, color in enumerate(COLORS):
            x = WIDTH // 2 - 180 + i * 72
            pygame.draw.circle(CANVAS, color, (x, 330 + math.sin(pygame.time.get_ticks() / 250 + i) * 8), 24)
            pygame.draw.circle(CANVAS, WHITE, (x - 7, 322 + math.sin(pygame.time.get_ticks() / 250 + i) * 8), 6)
        button = pygame.Rect(WIDTH // 2 - 115, 420, 230, 70)
        pygame.draw.rect(CANVAS, (74, 205, 145), button, border_radius=18)
        draw_text(CANVAS, "PLAY", BIG, WHITE, button.center)
        draw_text(CANVAS, "Match 3 • Build combos • Make special gems", SMALL, MUTED, (WIDTH // 2, 610))
        pygame.draw.rect(CANVAS, PANEL, SCORES_BUTTON, border_radius=16)
        draw_text(CANVAS, "HIGH SCORES", FONT, (255, 215, 100), SCORES_BUTTON.center)
        return button

    def draw_scores(self):
        CANVAS.fill(BG)
        draw_text(CANVAS, "HIGH SCORES", BIG, (255, 215, 100), (WIDTH // 2, 80))
        online = self.online.scores
        if online is None:
            status, scores = "Connecting...", []
        elif online is False:
            status, scores = "Offline - showing this device's scores", load_scores()
        else:
            status, scores = "Online leaderboard", online
        draw_text(CANVAS, status, SMALL, MUTED, (WIDTH // 2, 125))
        if not scores and online is not None:
            draw_text(CANVAS, "No scores yet. Finish a game to get on the board!",
                      FONT, MUTED, (WIDTH // 2, 320))
        elif scores:
            columns = ((150, "RANK"), (300, "NAME"), (470, "SCORE"), (590, "COMBO"), (730, "DATE"))
            for x, heading in columns:
                draw_text(CANVAS, heading, SMALL, MUTED, (x, 165))
            for i, e in enumerate(scores):
                y = 205 + i * 41
                color = (255, 225, 92) if i == 0 else WHITE
                values = (i + 1, e["name"], e["score"], f"x{e['combo']}", e["date"])
                for (x, _), value in zip(columns, values):
                    draw_text(CANVAS, str(value), FONT, color, (x, y))
        pygame.draw.rect(CANVAS, PANEL, BACK_BUTTON, border_radius=16)
        draw_text(CANVAS, "BACK", FONT, WHITE, BACK_BUTTON.center)

    def draw_game(self):
        CANVAS.fill(BG)
        draw_text(CANVAS, "GEM POP", BIG, (255, 215, 100), (WIDTH // 2, 54))
        draw_text(CANVAS, f"SCORE  {self.shown_score}", FONT, WHITE, (160, 110))
        draw_text(CANVAS, f"MOVES  {self.moves}", FONT, WHITE, (WIDTH - 160, 110))
        self.draw_board()
        draw_text(CANVAS, self.message, SMALL, (255, 220, 135), (WIDTH // 2, 708))
        # Special-item legend
        legends = [("row", "4 horizontal"), ("column", "4 vertical"), ("bomb", "T / L match"), ("rainbow", "5 in a row")]
        for i, (kind, label) in enumerate(legends):
            x = 110 + i * 175
            pygame.draw.circle(CANVAS, SPECIAL_COLORS[kind], (x, 682), 12)
            draw_text(CANVAS, label, SMALL, MUTED, (x + 66, 682))

        for particle in self.particles:
            particle.draw(CANVAS)
        for popup in self.popups:
            x, y, life, symbol, color = popup
            draw_text(CANVAS, symbol, FONT, color, (int(x), int(y)))
        self.draw_combo_bar()
        self.draw_dice()
        self.draw_praise()
        if self.flash:
            glow = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            glow.fill((255, 255, 255, self.flash))
            CANVAS.blit(glow, (0, 0))
        if self.state == "over":
            overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            overlay.fill((5, 7, 20, 240 if self.naming else 190))
            CANVAS.blit(overlay, (0, 0))
            if self.naming:
                self.draw_name_entry()
            else:
                self.draw_results()

    def draw_button(self, rect, text):
        pygame.draw.rect(CANVAS, PANEL, rect, border_radius=16)
        pygame.draw.rect(CANVAS, MUTED, rect, 2, border_radius=16)
        draw_text(CANVAS, text, FONT, WHITE, rect.center)

    def draw_name_entry(self):
        title = "NEW HIGH SCORE!" if self.new_best else "OUT OF MOVES!"
        draw_text(CANVAS, title, BIG, WHITE, (WIDTH // 2, 55))
        draw_text(CANVAS, f"Final score: {self.score}", FONT, (255, 220, 135), (WIDTH // 2, 115))
        pygame.draw.rect(CANVAS, PANEL, NAME_BOX, border_radius=12)
        name = f"{self.player_name}_" if self.player_name else "Tap to type your name"
        draw_text(CANVAS, name, FONT, WHITE if self.player_name else MUTED, NAME_BOX.center)
        self.draw_button(POST_BUTTON, "POST ONLINE")
        self.draw_button(KEEP_BUTTON, "SAVE HERE ONLY")

    def draw_results(self):
        draw_text(CANVAS, "OUT OF MOVES!", BIG, WHITE, (WIDTH // 2, 290))
        if self.new_best:
            draw_text(CANVAS, "NEW HIGH SCORE!", FONT, (255, 225, 92), (WIDTH // 2, 225))
        draw_text(CANVAS, f"Final score: {self.score}", FONT, (255, 220, 135), (WIDTH // 2, 350))
        draw_text(CANVAS, f"Best combo: x{self.best_combo}", SMALL, MUTED, (WIDTH // 2, 390))
        self.draw_button(AGAIN_BUTTON, "PLAY AGAIN")
        self.draw_button(MENU_BUTTON, "MENU")

    def update_fx(self):
        if self.shown_score < self.score:  # score ticks upward
            self.shown_score += max(1, (self.score - self.shown_score) // 8)
        self.flash = max(0, self.flash - 6)
        self.dice_timer = max(0, self.dice_timer - 1)
        if self.combo_timer and not self.turn:
            self.combo_timer -= 1
        if self.praise:
            self.praise[1] -= 1
            if not self.praise[1]:
                self.praise = None
        for pos, anim in list(self.anims.items()):
            anim[2] += 1
            if anim[2] >= anim[3]:
                del self.anims[pos]
        if self.shake_frames:
            self.shake_frames -= 1
        if self.turn and self.state == "playing":
            try:
                next(self.turn)
            except StopIteration:
                self.turn = None
        for particle in self.particles[:]:
            particle.update()
            if particle.life <= 0:
                self.particles.remove(particle)
        for popup in self.popups[:]:
            popup[1] -= 0.8
            popup[2] -= 1
            if popup[2] <= 0:
                self.popups.remove(popup)
        if self.message_timer > 0:
            self.message_timer -= 1

    def handle_release(self, pos):
        """Finish a swipe: swap the gem where it began with its neighbour."""
        start, self.press_pos = self.press_pos, None
        if not start or self.state != "playing" or self.turn:
            return
        dx, dy = pos[0] - start[0], pos[1] - start[1]
        if max(abs(dx), abs(dy)) < SWIPE_DISTANCE:
            return  # just a tap
        c, r = (start[0] - BOARD_X) // CELL, (start[1] - BOARD_Y) // CELL
        if abs(dx) > abs(dy):
            nr, nc = r, c + (1 if dx > 0 else -1)
        else:
            nr, nc = r + (1 if dy > 0 else -1), c
        if all(0 <= v < GRID for v in (r, c, nr, nc)):
            self.swap((r, c), (nr, nc))
        self.selected = None

    def handle_over_click(self, pos):
        if self.naming:
            if NAME_BOX.collidepoint(pos):
                pygame.key.stop_text_input()
                pygame.key.start_text_input()  # reopen a closed keyboard
            elif POST_BUTTON.collidepoint(pos) and self.player_name.strip():
                self.finish_name()
            elif KEEP_BUTTON.collidepoint(pos):
                self.finish_name(upload=False)
        elif AGAIN_BUTTON.collidepoint(pos):
            self.reset()
            self.state = "playing"
        elif MENU_BUTTON.collidepoint(pos):
            self.state = "menu"

    def handle_click(self, pos):
        if self.state != "playing" or self.turn:
            return  # ignore clicks while gems are moving
        x, y = pos
        c = (x - BOARD_X) // CELL
        r = (y - BOARD_Y) // CELL
        if not (0 <= r < GRID and 0 <= c < GRID):
            self.selected = None
            return
        clicked = (int(r), int(c))
        if self.selected is None:
            self.selected = clicked
        elif clicked == self.selected:
            self.selected = None
        else:
            r1, c1 = self.selected
            r2, c2 = clicked
            if abs(r1 - r2) + abs(c1 - c2) == 1:
                self.swap(self.selected, clicked)
            self.selected = None


def main():
    game = Game()
    play_button = pygame.Rect(WIDTH // 2 - 115, 420, 230, 70)
    running = True
    while running:
        CLOCK.tick(60)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                if game.naming:
                    game.finish_name(upload=False)
                running = False
            elif event.type == pygame.APP_WILLENTERBACKGROUND:
                if game.naming:  # Android may close the app while it is hidden
                    game.finish_name(upload=False)
            elif event.type == pygame.TEXTINPUT and game.naming:
                game.add_text(event.text)
            elif event.type == pygame.KEYDOWN and game.naming:
                game.type_name(event)
            elif event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_AC_BACK):
                    if game.state in ("playing", "over", "scores"):
                        game.state = "menu"
                        game.selected = None
                    else:
                        running = False
                elif event.key == pygame.K_r and game.state == "over":
                    game.reset()
                    game.state = "playing"
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if game.state == "menu":
                    if play_button.collidepoint(event.pos):
                        game.reset()
                        game.state = "playing"
                    elif SCORES_BUTTON.collidepoint(event.pos):
                        game.state = "scores"
                        game.online.refresh()
                elif game.state == "scores":
                    if BACK_BUTTON.collidepoint(event.pos):
                        game.state = "menu"
                elif game.state == "over":
                    game.handle_over_click(event.pos)
                else:
                    game.press_pos = event.pos
                    game.handle_click(event.pos)
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                game.handle_release(event.pos)

        game.update_fx()
        if game.state == "menu":
            play_button = game.draw_menu()
        elif game.state == "scores":
            game.draw_scores()
        else:
            game.draw_game()
        SCREEN.fill(BG)
        SCREEN.blit(CANVAS, game.shake_offset() if game.state in ("playing", "over") else (0, 0))
        pygame.display.flip()

    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()