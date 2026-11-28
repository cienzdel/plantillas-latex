#!/usr/bin/env python3
"""texdiff: documento LaTeX de revisión (vista dividida) entre dos versiones de un .tex.

Uso:
  python texdiff.py ANTIGUO.tex NUEVO.tex SALIDA.tex [--titulo T] [--etiqueta-antigua A]
         [--etiqueta-nueva N] [--notas NOTAS.tex] [--completo]

- Reutiliza el preámbulo de NUEVO.tex (macros, estilo, \\input{config}), así que SALIDA.tex
  debe estar en la misma carpeta que NUEVO.tex. Motor: el del comentario mágico de NUEVO.tex.
- Divide el cuerpo en bloques (párrafos separados por línea en blanco), los empareja y, en los
  que cambian, marca palabra a palabra \\del{lo suprimido} y \\add{lo añadido} en dos columnas
  (antes | después). Los títulos (\\section, \\punto, \\anexo...) dan el contexto de cada cambio.
- Sin --completo solo salen los bloques que cambian; con --completo sale también el resto.
- --notas: fragmento LaTeX que se pone al principio (p. ej., cambios de formato o del .sty,
  que no están en el cuerpo).
"""
import argparse, difflib, re, sys

HEADINGS = ['section', 'subsection', 'subsubsection', 'section*', 'subsection*', 'punto',
            'subpunto', 'anexo', 'articulo', 'capitulo', 'disposicion', 'titulo']
TEXT_ARG = {'textbf', 'textit', 'emph', 'textsc', 'underline', 'footnote', 'punto', 'subpunto',
            'anexo', 'section', 'subsection', 'subsubsection', 'paragraph', 'item', 'mbox',
            'textup', 'textsf', 'textrm', 'MIRASNATI', 'cierre', 'caption', 'text', 'textmd'}
STRUCT = re.compile(r'^\s*\\(switchcolumn\*?|begin\{paracol\}\{\d\}|end\{paracol\}|clearpage|newpage|'
                    r'pagebreak|vfill|bigskip|medskip)\s*$')
TEXTLIKE_CMD = re.compile(r'^\\[%&#_,;! ]$')
TOKEN = re.compile(r'\\[a-zA-Z@]+\*?|\\.|[{}\[\]$]|\s+|[^\s\\{}\[\]$]+')


def split_doc(src):
    pre, rest = src.split('\\begin{document}', 1)
    body = rest.split('\\end{document}', 1)[0]
    return pre, body


def strip_comments(text):
    out = []
    for line in text.split('\n'):
        m = re.search(r'(?<!\\)%', line)
        if m:
            if line[:m.start()].strip() == '':
                continue  # línea de comentario entera: fuera (no rompe párrafos)
            line = line[:m.start()].rstrip()
        out.append(line)
    return '\n'.join(out)


def blocks(body):
    body = strip_comments(body)
    res = []
    for b in re.split(r'\n\s*\n', body):
        lines = [l for l in b.split('\n') if not STRUCT.match(l)]
        b = '\n'.join(lines).strip()
        if b:
            res.append(b)
    return res


def heading_of(block):
    """Si el bloque empieza por un título, devuelve (titulo_latex, resto)."""
    m = re.match(r'\\(%s)\s*\{' % '|'.join(re.escape(h) for h in HEADINGS), block)
    if not m:
        return None, block
    i = m.end(); depth = 1
    while i < len(block) and depth:
        depth += {'{': 1, '}': -1}.get(block[i], 0) if block[i - 1] != '\\' else 0
        i += 1
    return block[m.end():i - 1], block[i:].strip()


def norm(b):
    return re.sub(r'\s+', ' ', b).strip()


def mark(tokens, flags, macro):
    """Envuelve en \\macro{} las secuencias de texto marcadas; nunca corta grupos ni comandos."""
    # Clasifica cada token: 'txt' (resaltable), 'sp' (espacio), 'raw' (no tocar).
    kinds = []
    stack = []          # por cada '{' o '[' abierto: True si su contenido es resaltable
    math = False
    prev_cmd = None     # comando cuyo argumento puede venir a continuación (sin espacio)
    for t in tokens:
        textual = all(s[0] for s in stack) if stack else True
        if t == '$':
            math = not math; kinds.append('raw'); prev_cmd = None; continue
        if math:
            kinds.append('raw'); continue
        if t in '{[':
            if prev_cmd is not None:
                stack.append((t == '{' and prev_cmd in TEXT_ARG and textual, prev_cmd))
            else:
                stack.append((t == '{' and textual, None))
            kinds.append('raw'); prev_cmd = None; continue
        if t in '}]':
            # tras cerrar un argumento puede venir otro del mismo comando
            prev_cmd = stack.pop()[1] if stack else None
            kinds.append('raw')
            continue
        if t.isspace():
            kinds.append('sp'); prev_cmd = None; continue
        if t.startswith('\\'):
            if TEXTLIKE_CMD.match(t) and textual:
                kinds.append('txt'); prev_cmd = None
            else:
                kinds.append('raw'); prev_cmd = t[1:].rstrip('*')
            continue
        kinds.append('txt' if textual else 'raw'); prev_cmd = None
    # prev_cmd se mantiene entre '}' y '{' contiguos (args múltiples): rehacer con esa regla
    out = []; run = []
    def flush():
        if not run:
            return
        # sin espacios al principio ni al final del resaltado
        a = 0; b = len(run)
        while a < b and run[a].isspace(): a += 1
        while b > a and run[b - 1].isspace(): b -= 1
        out.extend(run[:a])
        if a < b:
            out.append('\\%s{%s}' % (macro, ''.join(run[a:b])))
        out.extend(run[b:])
        run.clear()
    for t, k, f in zip(tokens, kinds, flags):
        if f and k in ('txt', 'sp'):
            run.append(t)
        else:
            flush(); out.append(t)
    flush()
    return ''.join(out)


def arg_aware_kinds_fix(tokens):
    return tokens


def word_diff(a, b):
    ta = TOKEN.findall(a); tb = TOKEN.findall(b)
    # compara sin distinguir tipos de espacio
    ka = [' ' if t.isspace() else t for t in ta]
    kb = [' ' if t.isspace() else t for t in tb]
    sm = difflib.SequenceMatcher(None, ka, kb, autojunk=False)
    fa = [False] * len(ta); fb = [False] * len(tb)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ('delete', 'replace'):
            for i in range(i1, i2): fa[i] = True
        if op in ('insert', 'replace'):
            for j in range(j1, j2): fb[j] = True
    # un espacio suelto entre dos cambios también se marca (resaltado continuo)
    for toks, fl in ((ta, fa), (tb, fb)):
        for i in range(1, len(toks) - 1):
            if toks[i].isspace() and fl[i - 1] and fl[i + 1]:
                fl[i] = True
    return mark(ta, fa, 'del'), mark(tb, fb, 'add')


def pair(old, new):
    """Empareja bloques: lista de (antiguo|None, nuevo|None)."""
    sm = difflib.SequenceMatcher(None, [norm(x) for x in old], [norm(x) for x in new], autojunk=False)
    res = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal':
            res += [(old[i], new[j1 + k]) for k, i in enumerate(range(i1, i2))]
            continue
        A = list(range(i1, i2)); B = list(range(j1, j2))
        # emparejamiento voraz en orden por parecido
        j0 = 0
        for i in A:
            best, bj = 0.0, None
            for j in B[j0:]:
                r = difflib.SequenceMatcher(None, norm(old[i]), norm(new[j]), autojunk=False).ratio()
                if r > best:
                    best, bj = r, j
            if bj is not None and best >= 0.45:
                for j in B[j0:B.index(bj)]:
                    res.append((None, new[j]))
                res.append((old[i], new[bj])); j0 = B.index(bj) + 1
            else:
                res.append((old[i], None))
        for j in B[j0:]:
            res.append((None, new[j]))
    return res


PREAMBLE_EXTRA = r'''
% ---- texdiff: resaltado y vista dividida ----
\makeatletter
\@ifpackageloaded{xcolor}{}{\usepackage{xcolor}}
\@ifpackageloaded{paracol}{}{\usepackage{paracol}}
\@ifpackageloaded{needspace}{}{\usepackage{needspace}}
\makeatother
\definecolor{DelFondo}{HTML}{FFCECB}
\definecolor{AddFondo}{HTML}{ACEEBB}
\definecolor{DiffGris}{HTML}{6B7280}
%(highlight)s
\newcommand{\nada}{{\color{DiffGris}\emph{(sin texto equivalente)}}}
\newcommand{\cabeceradiff}[1]{{\footnotesize\bfseries\color{DiffGris}\MakeUppercase{#1}}\par\vspace{-2pt}{\color{DiffGris!50}\rule{\linewidth}{0.4pt}}\par}
\newcommand{\contexto}[1]{\par\Needspace{9\baselineskip}\vspace{10pt}{\bfseries #1\par}\vspace{2pt}}
\newenvironment{cambio}{\par\Needspace{7\baselineskip}\small\setlength{\parskip}{5pt}\setlength{\columnsep}{2em}%
  \setlength{\columnseprule}{0.4pt}\colseprulecolor{DiffGris!50}\begin{paracol}{2}}{\end{paracol}\par}
'''
HL_LUA = r'''\usepackage{luacolor}\usepackage{lua-ul}
\newcommand{\del}[1]{\highLight[DelFondo]{#1}}
\newcommand{\add}[1]{\highLight[AddFondo]{#1}}'''
HL_PDF = r'''\usepackage{soul}
\newcommand{\del}[1]{{\sethlcolor{DelFondo}\hl{#1}}}
\newcommand{\add}[1]{{\sethlcolor{AddFondo}\hl{#1}}}'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('antiguo'); ap.add_argument('nuevo'); ap.add_argument('salida')
    ap.add_argument('--titulo', default='Cambios entre versiones')
    ap.add_argument('--etiqueta-antigua', default='Versión anterior')
    ap.add_argument('--etiqueta-nueva', default='Versión nueva')
    ap.add_argument('--notas'); ap.add_argument('--completo', action='store_true')
    a = ap.parse_args()
    old_src = open(a.antiguo, encoding='utf-8').read()
    new_src = open(a.nuevo, encoding='utf-8').read()
    pre, new_body = split_doc(new_src)
    _, old_body = split_doc(old_src)
    engine = re.search(r'%\s*!TEX program\s*=\s*(\w+)', new_src)
    engine = engine.group(1) if engine else 'pdflatex'
    lua = engine == 'lualatex'
    pre = re.sub(r'^%\s*!TEX program.*\n', '', pre)
    pre = re.sub(r'pdftitle=\{[^}]*\}', 'pdftitle={%s}' % a.titulo, pre)

    out = ['% !TEX program = ' + engine,
           '% Generado con texdiff.py: no se edita a mano (se regenera).', pre.rstrip(),
           PREAMBLE_EXTRA.replace('%(highlight)s', HL_LUA if lua else HL_PDF),
           '\\begin{document}', '',
           # cabecera estándar del MIC si el estilo la define; si no, título sencillo
           '\\ifdefined\\cabecera\\cabecera{Revisión · cambios entre versiones}{%s}{%s $\\to$ %s}\\else' % (
               a.titulo, a.etiqueta_antigua, a.etiqueta_nueva),
           '{\\fontsize{15}{19}\\selectfont\\bfseries %s\\par}\\vspace{2pt}' % a.titulo,
           '{%s $\\to$ %s\\par}\\vspace{6pt}\\fi' % (a.etiqueta_antigua, a.etiqueta_nueva),
           'Se muestran %s. A la izquierda, la %s; a la derecha, la %s, con \\del{lo suprimido} y \\add{lo añadido} resaltados.' % (
               'todos los bloques del cuerpo' if a.completo else 'solo los bloques del cuerpo que cambian, agrupados por punto',
               a.etiqueta_antigua.lower(), a.etiqueta_nueva.lower()), '']
    if a.notas:
        out += [open(a.notas, encoding='utf-8').read().strip(), '']

    ctx = None; ctx_printed = None; n = 0
    for o, nw in pair(blocks(old_body), blocks(new_body)):
        ho, ro = heading_of(o) if o else (None, None)
        hn, rn = heading_of(nw) if nw else (None, None)
        h = hn if hn is not None else ho
        if h is not None:
            ctx = h
        changed = (o is None) or (nw is None) or norm(o) != norm(nw)
        if not changed and not a.completo:
            continue
        if not changed:
            if ctx != ctx_printed and h is not None:
                out.append('\\contexto{%s}' % h); ctx_printed = ctx
            out += [rn if rn is not None else nw, '']
            continue
        n += 1
        if ctx != ctx_printed and ctx is not None and not (ho is not None and hn is not None and ho != hn):
            out.append('\\contexto{%s}' % ctx); ctx_printed = ctx
        if o is not None and nw is not None:
            if ho != hn and ho is not None and hn is not None:
                dh, ah = word_diff(ho, hn)
                out.append('\\contexto{%s}' % ah); ctx_printed = ctx
                left_h, right_h = dh, ah
            else:
                left_h = right_h = None
            L, R = word_diff(ro, rn)
            if left_h is not None:
                L = '\\textbf{%s}\n\n%s' % (left_h, L); R = '\\textbf{%s}\n\n%s' % (right_h, R)
        elif o is None:
            L = '\\nada'; R = mark(TOKEN.findall(nw), [True] * len(TOKEN.findall(nw)), 'add')
        else:
            L = mark(TOKEN.findall(o), [True] * len(TOKEN.findall(o)), 'del'); R = '\\nada'
        out += ['\\begin{cambio}', '\\cabeceradiff{%s}' % a.etiqueta_antigua, '\\switchcolumn',
                '\\cabeceradiff{%s}' % a.etiqueta_nueva, '\\switchcolumn*',
                L, '\\switchcolumn', R, '\\end{cambio}', '']
    out.append('\\end{document}')
    open(a.salida, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
    print('bloques con cambios:', n, '| motor:', engine)


if __name__ == '__main__':
    main()
