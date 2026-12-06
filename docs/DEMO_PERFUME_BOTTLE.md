# Demonstration: a perfume bottle, start to finish

This is the full-workflow check of AI Blender Studio Assistant: a perfume bottle (body, neck, cap), organised,
given materials, framed by a product camera and lit, built **only through MCP tool calls**, with undo,
confirmation and error handling tested along the way.

It is an automated, repeatable test: [`tests/e2e/test_perfume_bottle.py`](../tests/e2e/test_perfume_bottle.py).

## What it proves, and what it does not

- It proves that the 22 MCP tools work **together, in sequence**, through the real connection
  (MCP client → MCP server → TCP → add-on in Blender), on Blender 5.0, 5.1 and 5.3, and that the result is
  exactly the scene that was asked for.
- The calls are **scripted**: the test decides which tool to call and with what. It does **not** show that an
  AI model would choose these calls by itself; that depends on the model and the prompt, and is not tested here.
- The two confirmations (deleting the default Cube and Light, applying the cap's scale) are given by **test code
  inside the throwaway Blender**, which calls the same function as the Confirm button. In real use a person
  clicks Confirm in Blender. Nothing outside Blender can confirm.

## Run it

Needs Blender 5.0 or newer and the MCP server's environment (see [INSTALL.md](INSTALL.md)). It starts its own
throwaway Blender (factory settings, temporary folders, temporary shared password, a free port), so it never
touches your Blender, your files or your settings.

```powershell
cd mcp_server
$env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
$env:BSA_DEMO_OUT = "$HOME/perfume-demo"   # optional: keep the results
.venv/Scripts/python -m unittest discover -s ../tests/e2e -p test_perfume_bottle.py -v
```

On Linux or macOS use `export` and `.venv/bin/python`. With `BSA_DEMO_OUT` set, that folder keeps:

| File | What it is |
|---|---|
| `perfume_bottle.blend` | the finished scene (a throwaway file, open it in Blender to look around) |
| `cycles.png`, `blender_eevee.png` | small renders of it (16 Cycles samples, 8 EEVEE samples: quick, not final quality) |
| `cycles.exr`, `blender_eevee.exr` | the same renders, linear, for measuring |
| `calls.json` | every tool call made, with its arguments and its full result |

`REQUIRE_EEVEE=1` makes an EEVEE render that cannot run (for example, no GPU or no OpenGL) a failure; without it
that one test is reported as skipped, with the reason. CI sets it.

The two pictures in the README are made from this `perfume_bottle.blend` by
[`tools/docs_visuals.py`](../tools/docs_visuals.py): a Cycles render with more samples, and a screenshot of a real
Blender window with the add-on's panel and a request waiting for Confirm. Both are saved without metadata:
Blender would otherwise write the `.blend` file's full path, with your user name, into the render.

## The workflow

All sizes are in meters. Names Blender chooses (`Cube`, `Cylinder`) are read from the results, not assumed.

| # | Tool | What it does |
|---|---|---|
| 0 | `ping`, `inspect_scene` | connect, look at the starting scene |
| 1 | `delete_objects` | remove the default Cube and Light; **waits for Confirm in Blender** |
| 2 | `create_objects` | body (box 0.06 × 0.035 × 0.075), neck (cylinder ⌀ 0.014 × 0.01, 48 sides), backdrop (0.6 × 0.6 plane) |
| 3 | `rename_object` ×2 | `Cube` → `Bottle Body`, `Cylinder` → `Bottle Neck` |
| 4 | `transform_object` ×2 | body on the backdrop, neck on top of the body |
| 5 | `duplicate_object` | cap = a copy of the neck, 2 cm higher |
| 6 | `transform_object` | cap: scale to ⌀ 0.024 × 0.03, turn 22.5° |
| 7 | `apply_transform` | bake the cap's rotation and scale into its mesh; **waits for Confirm in Blender** |
| 8 | `create_collection` ×2, `move_to_collection` ×2, `rename_collection` | "Bottle" (renamed "Perfume Bottle") and "Studio" |
| 9 | `create_material` ×4, `assign_material` ×4, `update_material` | Glass, Gold, Cap Black, Studio Grey; Gold made glossier |
| 10 | `create_camera`, `frame_camera`, `set_camera` | 85 mm "Product Camera", hero view with a 12 % margin, made the scene camera |
| 11 | `create_three_point_lighting` | key, fill and rim area lights around the bottle, relative to the camera |
| 12 | `create_light`, `update_light` | a small warm spot on the cap, then dimmed |
| 13 | `delete_objects` | a delete nobody confirms: it is cancelled and nothing changes |
| 14 | `select_objects`, `inspect_scene`, `get_object` ×3 | select the bottle, inspect the finished scene |

Between those steps, 15 calls that **must be refused** are made, and the whole scene is compared before and after
each one: a duplicate object name, renaming to a taken name, a negative size, a misspelled object (`Bottle Bdy`,
answered with "did you mean ['Bottle Body', …]"), a taken collection name, a move that includes a missing object,
a taken material name, an invalid color (`#GG0000`), an assignment that includes a missing object, framing with a
missing camera, framing a camera instead of geometry, an unknown view, three-point lighting twice with the same
names, an intensity of 0 and a sun-only setting on a spot light. Each one changes nothing, and the next valid call
works.

## What is checked

The finished scene is saved to a temporary file and **reloaded in a fresh Blender**, which measures it with plain
Blender Python (not the add-on's code):

- the 10 expected objects exist, in the right collections, and nothing else;
- exact dimensions of body, neck and cap (to 10 µm), centered on one axis and stacked without gaps;
- the cap's scale and rotation were really baked (scale 1, rotation 0, its own mesh);
- each part has its material, with the requested color, metallic, roughness and alpha;
- the scene camera is the 85 mm product camera, and every corner of the bottle's bounding box is in front of it
  and inside the frame, at least 10 % from each edge (12 % was asked for; perspective framing is allowed 2 %
  of slack), with the bottle spanning over 70 % of the frame;
- three area lights hidden from the camera, plus the dimmed spot light;
- nothing was leaked: the only newly unused data is the mesh and light the confirmed delete left behind;
- one render each with Cycles and EEVEE: no invalid pixels, the bottle is visible, little clipping;
- every successful call created exactly one undo step, all 22 tools were called, and the shared password never
  appears in any result.

The undo side is tested in a real Blender window (Ctrl+Z needs one), in
[`tests/gui/gui_harness.py`](../tests/gui/gui_harness.py): the same kind of workflow, 17 changing calls and one
refused call, is undone one step at a time (each step lands exactly on the scene before that call, so the refused
call added no step) and then redone.

## Try it with Claude in your own Blender

Use a **new, unsaved file**, never a real project. With the add-on's server started and Claude connected, ask in
small steps, for example:

1. "Delete the default cube and light." (Confirm in Blender when asked.)
2. "Make a perfume bottle: a glass body 6 × 3.5 × 7.5 cm, a gold neck 1.4 cm wide and 1 cm tall on top, and a
   black cap 2.4 cm wide and 3 cm tall on the neck. Put the parts in a 'Perfume Bottle' collection."
3. "Add a grey backdrop plane under it."
4. "Create an 85 mm product camera with a hero view of the bottle and make it the active camera."
5. "Add three-point lighting for the bottle."

What Claude actually calls is up to the model; compare the result with the table above.

Two of the steps above need a person to click **Confirm** in Blender (deleting, applying scale). They are refused
while add-ons that run arbitrary Python for AI clients are enabled in that Blender (for example ahujasid's
Blender MCP or Blender Lab MCP), because those could click Confirm instead of you. Either use a separate Blender
profile with only AI Blender Studio installed, or do those two steps by hand.

## Limitations seen in this demonstration

- "Glass" is only alpha transparency: there is no transmission or index of refraction setting yet. In EEVEE,
  partly transparent materials are dithered by default, so with few samples (8 here) the glass looks speckled;
  more samples smooth it.
- The renders are small and quick on purpose; they check that the scene renders sensibly, not final quality.
- The lighting balance was calibrated with Blender's default dark-grey world; another world or an HDRI changes it.
