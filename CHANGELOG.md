# Changelog

All notable changes to AlchemyAnnotate will be documented in this file.

## [Unreleased]

## [1.6.1] - 2026-12-17

### Added
- Importing labels made elsewhere now handles photos with a rotation tag, as phones often add. If the labels were made on the turned photos, they are turned to fit. The app finds out from the file, or asks

### Changed
- Photos, annotations and classes in a COCO file keep their ids when you save. New ones get the next free number

### Fixed
- Labels made elsewhere were imported in the wrong place on photos that are stored upside down or mirrored, and in YOLO format also on photos stored on their side
- COCO files where photos on their side have the turned size were skipped on import

## [1.6.0] - 2026-12-17

### Added
- **Rename a class** with Rename Class, or by double-clicking it. The annotations on every photo follow. If the name is taken, you can merge the two classes
- Type a new class when changing the class of an annotation, with E, the right-click menu or the Class box
- Double-click an annotation to change its class

### Fixed
- Scrolling the mouse wheel over the Class box changed the class of the selected annotation, and over the Format box it started a format switch
- Clicking a selected annotation without moving it counted as a change. It added an undo step and removed COCO masks that the app can't edit

## [1.5.0] - 2026-12-17

### Added
- Deleting a class that is in use asks what to do with its annotations: move them to another class, delete them, or cancel
- **Create new annotations** now starts empty when a folder has annotations, and keeps the existing ones in a backup folder such as `annotations_yolo_backup_1`. Before, they were loaded and changed
- Warning about photos that differ only in their extension, such as `a.jpg` and `a.png`: in YOLO and VOC format they share one annotation file
- Damaged annotation and project files are reported, and a copy is kept with the ending `.damaged`

### Changed
- An annotation moved to the edge of the photo stops there and keeps its size
- Pasting keeps the size too, and always lands on the photo
- Exporting training data copies the photos by default if there are ignore regions, with those areas painted over
- The class list highlights the class used for new annotations
- The Class box under the annotation list shows the class of the selected annotation

### Fixed
- Deleting a class in YOLO format changed the meaning of the other labels, because the label files hold class numbers
- An annotation selected in the list was not the one that Delete, Edit Class and Copy worked on
- The Class box could not change an annotation to the class it already showed, and could change or delete one that was no longer selected
- Edit Class in the right-click menu did nothing
- Cancel still opened a folder that has annotations
- Starting new annotations after a format switch carried the old ones over
- A photo that can't be read left the previous photo open, so new annotations went to the wrong photo
- A photo that can't be read could be marked as clean, and so become a clean example for training
- A format switch or Export All that failed was not reported
- A moved or resized annotation could stick out of the photo on screen but not in the file
- Giving an ignore region a class left the photo marked as clean
- New classes could get the color of an existing one after a class was deleted
- Class names typed in the class panel were not checked
- Text and checkboxes that could not be read in the dark theme, and a cut-off text in the format switch window

## [1.4.1] - 2026-12-17

### Changed
- Toolbar buttons that are on, such as Draw Box, are highlighted in blue with a glow

### Fixed
- Exporting training data without copying the photos misplaced the annotations of photos with a rotation tag, as phones often add: training tools turn such photos. The export window now counts them, copies the photos by default, and warns if you turn that off

## [1.4.0] - 2026-12-17

### Added
- **Zoom buttons and keys**: Zoom In and Zoom Out in the toolbar and View menu (Ctrl++ and Ctrl+-)
- **Overview**: when part of the photo is out of view, a small picture of the whole photo shows a box around the zoomed part. Click or drag in it to move there. O hides or shows it
- **Drag to move the photo**: hold Space and drag, or just drag when drawing is off. The middle button still works

### Changed
- The mouse wheel zooms without holding Ctrl
- Zooming out stops when the whole photo is visible
- The points of a polygon being drawn keep the same size on screen at any zoom

### Fixed
- Zooming while drawing, resizing or moving an annotation made the photo jump away from the cursor
- Scrolling sideways zoomed out

## [1.3.0] - 2026-12-17

### Added
- **Checked and clean status**: mark a photo as checked with nothing to annotate (C, or the Checked Clean toolbar button). The sidebar shows to do, has annotations, and checked and clean. Adding an annotation withdraws the mark
- **Clean photos in COCO**: photos checked as clean are saved and exported without annotations, as are photos already listed in the COCO file. Photos that were only opened are left out
- Each COCO image entry has an `alchemyannotate_status` of `todo`, `draft`, `has_boxes` or `clean`
- **Photo filter**: show photos by status, class or low confidence. Previous and next follow the filter
- **Import COCO files** from any location (Ctrl+I), including COCO results lists. Photos are matched by file name. Photos that differ in size are skipped, and you choose what happens to photos you already annotated
- **Import YOLO labels folder**, with or without confidence values
- **Draft photos**: imported predictions are drafts until you approve the photo (V, or Approve Draft). Approving a photo with nothing left marks it clean
- The import dialog reminds you to mark unchecked labels as drafts when the file has no confidence values
- **Class groups**: put classes in a group (e.g. cat, dog and bird in animal), stored as the COCO supercategory
- **Ignore regions**: boxes or polygons to leave out of training (I). Stored in COCO as `iscrowd`, marked with `alchemyannotate_ignore`
- **Export Training Data**: writes COCO, YOLO or VOC with subclasses or groups to a new folder. Only finished photos are included unless you choose otherwise, optionally with copies of the photos that have ignore regions painted over
- **Extra COCO fields are kept**: confidence, notes and any other unknown field on annotations, images, categories and the file itself survive editing, undo and saving
- Annotation list shows the confidence of draft annotations, with all extra fields in the tooltip
- Warning before switching from COCO to a format that cannot store extra fields

### Changed
- Statistics count clean photos as finished and list the photos still to do
- Switching format exports the annotations in memory instead of re-reading the old files

### Fixed
- YOLO lines ending in a confidence value were dropped when loading. The confidence is shown but not written back to YOLO files
- COCO masks in RLE or with several parts were lost on save. They are shown as boxes and kept unless the box is moved or resized
- Opening a second folder could leave its first photo unloaded
- COCO categories without annotations were removed on save
- Editing a COCO folder without loading its existing annotations could remove other photos from the file
- Deleting the last annotation and quickly returning to the photo could bring it back
- Undo and redo of a step on another photo drew the annotation on the photo being shown, and could change a photo with the same name in the next folder
- Changes made less than half a second before opening another folder or quitting were lost. If they cannot be saved, you are asked before they are discarded
- After opening a folder without photos, further changes to the open photos were saved in that empty folder
- "Saved" was shown even when saving had failed

## [1.2.0] - 2026-04-02

### Added
- **Resize & move**: drag handles on selected boxes to resize; drag box body to move; polygon vertex dragging
- **Undo/Redo**: Ctrl+Z / Ctrl+Shift+Z with 50-action history for create, delete, modify operations
- **Right-click context menu**: Edit Class, Copy, Delete on any annotation
- **VOC polygon data loss warning**: warns before switching to VOC format when polygons exist
- **Copy/Paste annotations**: Ctrl+C / Ctrl+V with 15px offset on paste; works across images
- **Annotation statistics**: View > Statistics shows per-class counts, bbox/polygon breakdown
- **Drag-and-drop**: drop a folder (or file) onto the window to open it
- **Dark theme**: View > Dark Theme toggle with full QPalette dark mode
- **Zoom indicator**: current zoom percentage shown in status bar
- **Class name validation**: only allows letters, numbers, spaces, hyphens, underscores
- **Annotation labels on canvas**: View > Show Labels (L) overlays class names on each annotation
- **Keyboard shortcut help**: Help > Keyboard Shortcuts (F1) with full reference table

### Changed
- Edit menu reorganized with Undo, Redo, Copy, Paste, Delete sections
- Status bar now shows zoom percentage
- Class addition rejects empty/whitespace-only names

## [1.1.0] - 2026-04-01

### Added
- Polygon annotation support: click vertices to draw, double-click to close, right-click/Escape to cancel
- Draw Polygon toolbar button (P shortcut), mutually exclusive with Draw Box (B)
- YOLOv8-seg format support: read/write polygon annotations as normalized vertex lists
- COCO segmentation field: read/write polygon annotations with `segmentation` data
- `PolygonItem` canvas rendering with selection highlight and color support
- `AnnotationType` enum (BBOX, POLYGON) in constants
- Geometry helpers: `polygon_bounding_rect`, `normalize_points`, `denormalize_points`, `clamp_points_to_image`
- Tests for polygon model roundtrip, YOLO-seg I/O, COCO segmentation I/O, geometry helpers

### Changed
- `BoundingBox` model extended with `annotation_type` and `points` fields
- Box list panel now shows polygon entries as "class: polygon (N pts)"
- Canvas controller supports `DRAWING_POLYGON` state
- Header label changed from "Boxes" to "Annotations (N)"

## [0.1.1] - 2026-04-01

### Added
- Toolbar with Draw Box (toggle), Delete Box, and Edit Class buttons
- Keyboard shortcuts: B (toggle draw), E (edit class of selected box)
- ClassSelectDialog: unified dialog to pick existing class or create a new one when drawing a box
- Draw mode toggle: disable drawing to select/inspect boxes without accidental draws
- Canvas draw enable/disable support

### Changed
- Drawing a bounding box now always prompts for class selection (dropdown + new class input)
- Removed silent "object" default class fallback
- Last used class is pre-selected in the class prompt dialog

### Fixed
- Boxes could be created without a valid class when no active class was set

## [0.1.0] - 2026-04-01

### Added
- Initial release
- Bounding box annotation on images loaded from a folder
- Sidebar image list with labeled/unlabeled status indicators
- Class management: create, delete, assign via UI
- Export in YOLO, Pascal VOC, and COCO formats (separate annotation folders)
- Autosave with 500ms debounce after every change
- Manual save with Ctrl+S
- Format switching with export/convert prompt
- Existing annotation detection on folder open
- Project session file (alchemyannotate_project.json)
- Zoom (Ctrl+Scroll), pan (middle-click drag), fit-to-window (Ctrl+0)
- Keyboard navigation: A/Left (prev), D/Right (next), Del (delete box)
- Unit tests for all IO formats, annotation model, and annotation store
