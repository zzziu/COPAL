"""Text Scramble Animation Component.

Classic text-scramble effect: each character is randomly replaced with a
"dud" symbol then gradually resolves to the target text via a per-character
start/end frame queue running on requestAnimationFrame. Pattern popularized
by Justin Windle's TextScramble demo (https://codepen.io/soulwire/pen/mErPAK,
MIT, 2015) and widely re-implemented across the web. This is an independent
re-implementation; no third-party code was copied.
"""
import streamlit as st
import streamlit.components.v1 as components

from web.config import TOTAL_AGENTS


_PHRASES = {
    "ko": [
        "생명과학이 어려운 거 알아.",
        f"그래서 {TOTAL_AGENTS}명을 준비했어.",
        "궁금한 거 물어봐.",
        "이제 팀으로 일해.",
        "8개 연구 분야를 커버해.",
        "양자 컴퓨팅으로 신약의 미래를 앞당겨.",
        "걱정하지마.",
        "내가 힘이 되어줄께.",
    ],
    "en": [
        "Life science is hard. We know.",
        f"That's why we prepared {TOTAL_AGENTS} agents.",
        "Ask us anything.",
        "Let's work as a team.",
        "Covering 8 research domains.",
        "Quantum computing accelerates drug discovery.",
        "Don't worry.",
        "We've got your back.",
    ],
}


def render_text_scramble() -> None:
    """텍스트 스크램블 애니메이션 패널 — 글자별 무작위 dud → 정답 수렴"""
    lang = st.session_state.get("ui_lang", "ko")
    phrases = _PHRASES.get(lang, _PHRASES["ko"])
    phrases_js = ", ".join(f'"{p}"' for p in phrases)

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ background:transparent; overflow:hidden; }}

.scramble-wrap {{
  display:flex; align-items:center; justify-content:center;
  min-height:80px; padding:16px 24px;
  background:#fafafa;
  border-radius:16px;
  user-select:none;
}}

.scramble-text {{
  font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
  font-size:clamp(22px, 3.5vw, 34px);   /* Builder / Insight 와 동일 */
  font-weight:800;
  color:#1a1a1a;
  letter-spacing:-0.03em;
  line-height:1.3;
  text-align:center;
  white-space:nowrap;
}}

.scramble-text .dud {{
  color:#ccc;
}}

@media (prefers-reduced-motion: reduce) {{
  .scramble-text .dud {{ color:#1a1a1a; }}
}}
</style></head>
<body>
<div class="scramble-wrap">
  <div class="scramble-text" id="scrambleTarget"></div>
</div>
<script>
(function() {{
  const phrases = [{phrases_js}];
  const el = document.getElementById('scrambleTarget');
  const duds = '-_~\\/[]{{}}=#+*^?!'.split('');
  let phraseIdx = 0;
  let queue = [];
  let frame = 0;
  let rafId = null;
  let resolveCount = 0;

  // Check reduced motion preference
  const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function randomDud() {{
    return duds[Math.floor(Math.random() * duds.length)];
  }}

  function setText(newText) {{
    const oldText = el.textContent;
    const len = Math.max(oldText.length, newText.length);
    queue = [];
    resolveCount = 0;

    for (let i = 0; i < len; i++) {{
      const from = oldText[i] || '';
      const to = newText[i] || '';
      // stagger: each char starts resolving a bit later
      const start = Math.floor(Math.random() * 30);
      const end = start + Math.floor(Math.random() * 30) + 15;
      queue.push({{ from, to, start, end, char: '' }});
    }}

    frame = 0;
    cancelAnimationFrame(rafId);
    update();
  }}

  function update() {{
    let output = '';
    let complete = 0;

    for (let i = 0; i < queue.length; i++) {{
      let {{ from, to, start, end, char }} = queue[i];

      if (frame >= end) {{
        complete++;
        output += to;
      }} else if (frame >= start) {{
        // scrambling phase
        if (!char || Math.random() < 0.28) {{
          char = randomDud();
          queue[i].char = char;
        }}
        output += '<span class="dud">' + char + '</span>';
      }} else {{
        output += from;
      }}
    }}

    el.innerHTML = output;

    if (complete === queue.length) {{
      // All chars resolved — pause then move to next phrase
      setTimeout(() => {{
        phraseIdx = (phraseIdx + 1) % phrases.length;
        setText(phrases[phraseIdx]);
      }}, 5200);
    }} else {{
      frame++;
      rafId = requestAnimationFrame(update);
    }}
  }}

  // Init
  if (prefersReduced) {{
    // No animation — just cycle text
    el.textContent = phrases[0];
    let idx = 0;
    setInterval(() => {{
      idx = (idx + 1) % phrases.length;
      el.textContent = phrases[idx];
    }}, 3000);
  }} else {{
    setText(phrases[0]);
  }}
}})();
</script>
</body></html>"""

    components.html(html, height=90)   # Builder / Insight 와 동일


def render_text_scramble_single(
    text: str,
    bg: str = "#fafafa",
    fg: str = "#1a1a1a",
    dud: str = "#ccc",
    height: int = 110,
    font_size: str = "clamp(24px, 4vw, 36px)",
) -> None:
    """단일 문구를 스크램블 애니메이션으로 반복 표시

    Args:
        text: 표시할 단일 문구
        bg/fg/dud: 배경/본문/스크램블 색상
        height: iframe 높이 (px)
        font_size: 글자 크기 (CSS clamp 등)
    """
    safe_text = text.replace('"', '\\"')

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ background:transparent; overflow:hidden; }}
.scramble-wrap {{
  display:flex; align-items:center; justify-content:center;
  min-height:{height - 10}px; padding:16px 24px;
  background:{bg};
  border-radius:12px;
  user-select:none;
}}
.scramble-text {{
  font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
  font-size:{font_size};
  font-weight:800;
  color:{fg};
  letter-spacing:-0.02em;
  line-height:1.2;
  text-align:center;
  font-style:italic;
}}
.scramble-text .dud {{ color:{dud}; font-style:normal; }}
@media (prefers-reduced-motion: reduce) {{
  .scramble-text .dud {{ color:{fg}; }}
}}
</style></head>
<body>
<div class="scramble-wrap">
  <div class="scramble-text" id="scrambleTarget"></div>
</div>
<script>
(function() {{
  const phrase = "{safe_text}";
  const el = document.getElementById('scrambleTarget');
  const duds = '-_~\\\\/[]{{}}=#+*^?!'.split('');
  let queue = [];
  let frame = 0;
  let rafId = null;
  const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function randomDud() {{ return duds[Math.floor(Math.random() * duds.length)]; }}

  function setText(newText) {{
    const oldText = el.textContent;
    const len = Math.max(oldText.length, newText.length);
    queue = [];
    for (let i = 0; i < len; i++) {{
      const from = oldText[i] || '';
      const to = newText[i] || '';
      const start = Math.floor(Math.random() * 30);
      const end = start + Math.floor(Math.random() * 30) + 15;
      queue.push({{ from, to, start, end, char: '' }});
    }}
    frame = 0;
    cancelAnimationFrame(rafId);
    update();
  }}

  function update() {{
    let output = '';
    let complete = 0;
    for (let i = 0; i < queue.length; i++) {{
      let {{ from, to, start, end, char }} = queue[i];
      if (frame >= end) {{ complete++; output += to; }}
      else if (frame >= start) {{
        if (!char || Math.random() < 0.28) {{ char = randomDud(); queue[i].char = char; }}
        output += '<span class="dud">' + char + '</span>';
      }} else {{ output += from; }}
    }}
    el.innerHTML = output;
    if (complete === queue.length) {{
      // Resolved — pause then re-scramble back to same text
      setTimeout(() => {{
        // Reset with all empty to force full re-scramble
        el.textContent = ' '.repeat(phrase.length);
        setText(phrase);
      }}, 4000);
    }} else {{
      frame++;
      rafId = requestAnimationFrame(update);
    }}
  }}

  if (prefersReduced) {{
    el.textContent = phrase;
  }} else {{
    setText(phrase);
  }}
}})();
</script>
</body></html>"""

    components.html(html, height=height)
