# H884/H885 text-layer chain audit

## Existing evidence

- H762's retained decode does not carry the newer `WidgetRenderer_Default`,
  scene-watchdog or selector-4 instrumentation, so it cannot answer this
  producer question by itself. It remains the known successful presentation
  baseline, not a line-by-line source of modern scene events.
- H882 started the first `WidgetRenderer_Default` at `5133.395 s`; that process
  was killed by the 10-second scene-create watchdog at `5150.303 s`. A second
  instance started at `5184.790 s`, was killed at `5196.100 s`, and the first
  non-null selector 4 followed at `5197.872 s`.
- H883 started the first `WidgetRenderer_Default` at `3956.520 s`; it was killed
  by the same watchdog at `3968.875 s`. A second instance started at
  `4024.125 s`, sent `0x5b9173` at `4031.275 s`, and backboardd received the
  transfer in the same event-time interval. The first non-null selector 4 was
  at `4054.529 s`, followed by `NATIVE_FRAME` at `4065.693 s` with
  `nonblack=9241` and bbox `347,17-1034,1897`.
- The juxtaposition is repeatable but not sufficient for causation. It can
  describe a shared scene-creation dependency, not prove that the watchdog
  process caused the chrome-only surface.
- H883 `T7f05` proves CoreText created a font, PostScript name, attributed line
  and five test glyphs. It does not inspect a real lock-screen label or prove
  that the corresponding layer reached the first surface.
- `U` is an aggregate of input/window hooks and event entry/return bits. Its
  changes identify coverage, not the identity or state of a text layer.

## H884 observation contract

- Do not repeat the CoreText test and do not change display, power, watchdog,
  CPU or USB behavior.
- Reuse the existing SpringBoard stage worker and constructor trace.
- At four existing scene-probe ticks, walk the already-present application
  window/view/layer tree with fixed view/layer budgets.
- Record at most 12 unique text-capable objects. For each object record its
  process, thread, view/window/layer identity, class, bounds, hidden/alpha,
  layer opacity, contents presence, text/attributed-string length and color.
- Record the nearest `LayerHost.contextId` when visible through the existing
  ancestor chain. This is an association field, not proof of the final surface
  generation.
- Log the first eight layer commits, four transaction flushes and eight host
  context bindings with reserved but bounded markers. These logs bypass the
  exhausted 1024-line normal log budget while remaining capped.
- Encode snapshot/candidate/state/visible/commit/flush/context observations in
  unused SpringBoard stage bits 18-24. The existing `U` and `T` fields remain.
- No recursive unbounded traversal, no active framework load, no transaction
  flush, no display copy change and no new kernel thread.

## Acceptance

- If a non-empty, visible text object with a valid view/window and context is
  present before the first selector 4, the next question is paint/color or
  compositing.
- If text objects exist but all are hidden/transparent, fix that state path.
- If no text-capable object or non-empty text is present, the producer/scene
  creation path is the earliest remaining divergence.
- If a real commit follows non-empty text but the surface remains chrome-only,
  investigate the specific layer-to-context/surface relation rather than fonts.

## H885 sub-state follow-up

H884 proved that text-capable candidates, layer commits, transaction flushes
and a LayerHost context can coexist without the visible-text aggregate bit.
The bounded console representation was unavailable after H880, so H885 keeps
the same walk and uses seven previously unused stage bits:

- bit 25: at least one non-empty real text/attributed string was found;
- bit 26: a non-empty candidate was hidden;
- bit 27: a non-empty candidate had alpha or layer opacity at or below zero;
- bit 28: a non-empty candidate had positive bounds;
- bit 29: a non-empty candidate had an associated window;
- bit 30: a non-empty candidate had an associated LayerHost context;
- bit 31: a non-empty candidate had layer contents.

These bits are cumulative observations over the bounded walk. A set bit proves
that condition occurred; a clear bit means it was not observed in the executed
samples. They must be interpreted with bit 18 (snapshot ran) and bit 19
(candidate existed), not as per-object identities. No new thread, log path,
framework load or transaction flush is added.
