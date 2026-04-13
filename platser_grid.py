import pygame
import sys

pygame.init()

# Data: [col_A (hyllplats), col_B (pallplats), col_C (tom), col_D (hyllplats), col_E (pallplats)]
DATA = [
    ["",          "BB01011", "", "",          "BB02011"],
    ["",          "BB01021", "", "",          "BB02021"],
    ["",          "BB01031", "", "",          "BB02031"],
    ["",          "BB03011", "", "",          "BB04011"],
    ["",          "BB03021", "", "",          "BB04021"],
    ["",          "BB03031", "", "",          "BB04031"],
    ["BB05012A",  "BB05011", "", "BB06012A",  "BB06011"],
    ["BB05022A",  "BB05021", "", "BB06022A",  "BB06021"],
    ["BB05032A",  "BB05031", "", "BB06032A",  "BB06031"],
    ["BB07012A",  "BB07011", "", "BB08012A",  "BB08011"],
    ["BB07022A",  "BB07021", "", "BB08022A",  "BB08021"],
    ["BB07032A",  "BB07031", "", "BB08032A",  "BB08031"],
    ["BB11012A",  "BB11011", "", "BB12012A",  "BB12011"],
    ["BB11022A",  "BB11021", "", "BB12022A",  "BB12021"],
    ["BB13012A",  "BB13011", "", "BB14012A",  "BB14011"],
    ["BB13022A",  "BB13021", "", "BB14022A",  "BB14021"],
    ["BB13032A",  "BB13031", "", "BB14032A",  "BB14031"],
    ["BB15012A",  "BB15011", "", "BB16012A",  "BB16011"],
    ["BB15022A",  "BB15021", "", "BB16022A",  "BB16021"],
    ["BB15032A",  "BB15031", "", "BB16032A",  "BB16031"],
    ["BB17012A",  "BB17011", "", "BB18012A",  "BB18011"],
    ["BB17022A",  "BB17021", "", "BB18022A",  "BB18021"],
    ["BB17032A",  "BB17031", "", "BB18032A",  "BB18031"],
    ["BB19012A",  "BB19011", "", "BB20012A",  "BB20011"],
    ["BB19022A",  "BB19021", "", "BB20022A",  "BB20021"],
    ["BB19032A",  "BB19031", "", "BB20032A",  "BB20031"],
]

COL_LETTERS  = ["A",  "B",  "C", "D",  "E"]
COL_WIDTHS   = [90,   80,   28,  90,   80]
ROW_NUM_W    = 34
COL_HEADER_H = 22
ROW_H        = 20
PADDING_X    = 4
PADDING_Y    = 3

# Colors
C_BG          = (255, 255, 255)
C_HEADER_BG   = (242, 242, 242)
C_BORDER      = (188, 188, 188)
C_BORDER_DARK = (140, 140, 140)
C_HEADER_TXT  = (50,  50,  50)
C_HYLL        = (0,   102, 204)   # blå – hyllplats (slutar på A)
C_PALL        = (0,   102, 204)   # samma blå – pallplats
C_ROW_ALT     = (248, 248, 255)   # svag blå ton på varannan rad

total_w = ROW_NUM_W + sum(COL_WIDTHS) + 1
total_h = COL_HEADER_H + len(DATA) * ROW_H + 1

screen = pygame.display.set_mode((total_w, total_h))
pygame.display.set_caption("BB-platser – Platsanalys")

try:
    font      = pygame.font.SysFont("Consolas",   13)
    hdr_font  = pygame.font.SysFont("Arial",       12, bold=True)
except Exception:
    font      = pygame.font.SysFont(None, 14)
    hdr_font  = pygame.font.SysFont(None, 14, bold=True)


def col_x(col_idx):
    """Left edge of column col_idx (0-based)."""
    return ROW_NUM_W + sum(COL_WIDTHS[:col_idx])


def draw():
    screen.fill(C_BG)

    # ── Top-left corner cell ────────────────────────────────────────────────
    pygame.draw.rect(screen, C_HEADER_BG, (0, 0, ROW_NUM_W, COL_HEADER_H))
    pygame.draw.rect(screen, C_BORDER_DARK, (0, 0, ROW_NUM_W, COL_HEADER_H), 1)

    # ── Column headers (A B C D E) ─────────────────────────────────────────
    for i, (letter, w) in enumerate(zip(COL_LETTERS, COL_WIDTHS)):
        x = col_x(i)
        pygame.draw.rect(screen, C_HEADER_BG, (x, 0, w, COL_HEADER_H))
        pygame.draw.rect(screen, C_BORDER_DARK, (x, 0, w, COL_HEADER_H), 1)
        lbl = hdr_font.render(letter, True, C_HEADER_TXT)
        screen.blit(lbl, (x + w // 2 - lbl.get_width() // 2,
                          COL_HEADER_H // 2 - lbl.get_height() // 2))

    # ── Rows ───────────────────────────────────────────────────────────────
    for r, row in enumerate(DATA):
        y = COL_HEADER_H + r * ROW_H
        row_bg = C_ROW_ALT if r % 2 == 1 else C_BG

        # Row-number cell
        pygame.draw.rect(screen, C_HEADER_BG, (0, y, ROW_NUM_W, ROW_H))
        pygame.draw.rect(screen, C_BORDER_DARK, (0, y, ROW_NUM_W, ROW_H), 1)
        num = hdr_font.render(str(r + 1), True, C_HEADER_TXT)
        screen.blit(num, (ROW_NUM_W - num.get_width() - 5,
                          y + ROW_H // 2 - num.get_height() // 2))

        # Data cells
        for c, (val, w) in enumerate(zip(row, COL_WIDTHS)):
            x = col_x(c)
            pygame.draw.rect(screen, row_bg, (x, y, w, ROW_H))
            pygame.draw.rect(screen, C_BORDER, (x, y, w, ROW_H), 1)
            if val:
                color = C_HYLL if val.endswith("A") else C_PALL
                txt = font.render(val, True, color)
                screen.blit(txt, (x + PADDING_X,
                                  y + ROW_H // 2 - txt.get_height() // 2))

    pygame.display.flip()


clock = pygame.time.Clock()
while True:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            pygame.quit()
            sys.exit()
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            pygame.quit()
            sys.exit()

    draw()
    clock.tick(30)
