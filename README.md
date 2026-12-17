# AlchemyAnnotate - Lightweight Image Annotation Tool for Object Detection

AlchemyAnnotate is a free, open-source, desktop image annotation tool built with Python and PySide6. It provides a fast and intuitive interface for creating bounding box annotations used in training object detection models such as YOLO, Faster R-CNN, and SSD.

Export your annotations in **YOLO**, **Pascal VOC**, and **COCO** formats with a single click.

![AlchemyAnnotate Screenshot](assets/screenshot.png)

---

## Features

- **Bounding Box Annotation** - Draw, select, edit, and delete bounding boxes directly on images
- **Multi-Format Export** - Save annotations in YOLO, Pascal VOC (XML), and COCO (JSON) formats
- **Separate Annotation Folders** - Each format is stored in its own folder (`annotations_yolo/`, `annotations_voc/`, `annotations_coco/`) to prevent overwrites
- **Class Management** - Create, rename, merge, delete, and assign annotation classes through the UI with automatic color coding
- **Autosave** - Annotations are saved automatically after every change
- **Format Switching** - Switch between YOLO, VOC, and COCO at any time with automatic conversion of existing annotations
- **Existing Annotation Detection** - Automatically detects and loads previously saved annotations when opening a folder
- **Project Session File** - Remembers your last opened image, selected format, class list, and preferences across sessions
- **Image Navigation** - Browse images using sidebar, keyboard shortcuts, or arrow keys
- **Zoom and Pan** - Zoom with the mouse wheel and drag to move around, also while drawing. A small overview shows the whole image and marks the zoomed part
- **Review Status** - The sidebar shows which images are to do, draft, have annotations, or are checked and clean
- **Photo Filter** - Show images by status, class or low confidence, and step through only those
- **Import Predictions** - Load COCO files or YOLO labels from any location as drafts, then correct and approve them
- **Class Groups** - Annotate subclasses once, then train on subclasses or on groups
- **Ignore Regions** - Mark areas to leave out of training
- **Training Export** - Write a separate COCO, YOLO or VOC training set without touching your working files
- **Clean Examples** - Images checked as clean are included in COCO files without annotations, ready to use as negative examples
- **Extra COCO Fields** - Confidence, notes and other custom fields in a COCO file are kept when you edit and save

---

## Supported Annotation Formats

| Format | Output Folder | File Type | Used By |
|---|---|---|---|
| **YOLO** | `annotations_yolo/` | `.txt` per image + `classes.txt` | YOLOv5, YOLOv8, Ultralytics |
| **Pascal VOC** | `annotations_voc/` | `.xml` per image | Faster R-CNN, SSD, Detectron |
| **COCO** | `annotations_coco/` | Single `annotations.json` | COCO API, Detectron2, MMDetection |

---

## Supported Image Formats

JPG, JPEG, PNG, BMP, TIFF, WEBP

---

## Installation

### Install from PyPI (recommended)

```bash
pip install alchemyannotate
```

### Install from source

```bash
git clone https://github.com/kouya-marino/AlchemyAnnotate.git
cd AlchemyAnnotate
pip install .
```

### Development install

```bash
git clone https://github.com/kouya-marino/AlchemyAnnotate.git
cd AlchemyAnnotate
pip install -e ".[dev]"
```

### Requirements

- Python 3.10 or higher
- PySide6 (installed automatically)

---

## How to Use

### Launch the Application

```bash
python run.py
```

Or run as a Python module:

```bash
python -m alchemyannotate
```

Or if installed as a package:

```bash
alchemyannotate
```

### Annotation Workflow

1. **Open a Folder** - Click `File > Open Folder` or press `Ctrl+O` to select a folder containing your images
2. **Create Classes** - In the right panel, type a class name (e.g., "car", "person") and click **Add**
3. **Select a Class** - Click on a class in the class list to make it active
4. **Draw Bounding Boxes** - Left-click and drag on the image to draw a box around an object
5. **Navigate Images** - Use the sidebar, or press `A` / `D` to go to the previous / next image
6. **Edit Boxes** - Click a box to select it, then change its class from the dropdown or press `Delete` to remove it
7. **Save** - Annotations autosave after every change. Press `Ctrl+S` to force a manual save
8. **Switch Format** - Use the format selector in the status bar to switch between YOLO, VOC, and COCO

### Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+O` | Open image folder |
| `Ctrl+S` | Save annotations |
| `Ctrl+Q` | Quit application |
| `B` | Draw boxes (toggle) |
| `P` | Draw polygons (toggle): click the points, double-click to close, `Esc` or right-click to cancel |
| `E`, or double-click an annotation | Change its class, to an existing or a new one |
| `Delete` | Delete the selected annotation |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / redo |
| `Ctrl+C` / `Ctrl+V` | Copy / paste the selected annotation, also to another image |
| `C` | Mark image as checked and clean (toggle) |
| `V` | Approve a draft image |
| `I` | Toggle ignore regions |
| `Ctrl+I` | Import a COCO file or predictions |
| `A` or `Left Arrow` | Previous image |
| `D` or `Right Arrow` | Next image |
| `Ctrl+0` | Fit image to window |
| `Mouse wheel` | Zoom in / out at the cursor, also while drawing |
| `Ctrl++` / `Ctrl+-` | Zoom in / out |
| `Space` + drag, or middle-click drag | Move the image |
| Drag | Move the image, when drawing is off |
| `O` | Show or hide the overview of a zoomed image |
| `L` | Show or hide class names on the image |
| `F1` | Show all shortcuts |

---

## Project File

When you open a folder, AlchemyAnnotate creates an `alchemyannotate_project.json` file inside it. This file stores:

- Selected annotation format
- Class list
- Last opened image
- Autosave preferences
- Recently used class
- Images checked as clean or waiting for approval
- Class groups
- Ignore regions, when the format is YOLO or VOC

This allows you to resume your annotation session exactly where you left off.

---

## Project Structure

```
AlchemyAnnotate/
├── alchemyannotate/
│   ├── models/          # Data models (BoundingBox, ImageAnnotation, ProjectConfig)
│   ├── views/           # UI components (Canvas, Sidebar, Panels, Dialogs)
│   ├── controllers/     # Application logic (App, Canvas, Navigation controllers)
│   ├── services/        # IO, autosave, format conversion, image loading
│   └── utils/           # Constants, geometry helpers
├── tests/               # Unit tests for models, IO formats, and store
├── run.py               # Quick launcher
├── pyproject.toml       # Build configuration
└── requirements.txt     # Dependencies
```

---

## Running Tests

```bash
pip install -e ".[dev]"
pytest tests/ -v
```

---

## Dependencies

| Package | Version | Purpose |
|---|---|---|
| PySide6 | >= 6.6 | Qt6 GUI framework |

No other external dependencies. XML and JSON handling use Python standard library modules.

---

## Frequently Asked Questions

### What annotation format should I use?

- Use **YOLO** if you are training with Ultralytics YOLOv5, YOLOv8, or similar YOLO-based models
- Use **Pascal VOC** if you are training with Faster R-CNN, SSD, or frameworks that expect XML annotations
- Use **COCO** if you are using Detectron2, MMDetection, or the COCO evaluation API

### Can I switch formats after annotating?

Yes. AlchemyAnnotate will prompt you to export existing annotations to the new format when you switch.

### Can two photos have the same name with a different extension?

Use COCO format for such a folder. YOLO and VOC files are named after the photo without its extension, so `a.jpg` and `a.png` would share one file. AlchemyAnnotate warns you when you open such a folder.

### How do I rename a class?

Double-click it in the class list, or select it and click **Rename Class...**. The annotations on every photo get the new name. If another class already has that name, you can merge the two.

### What happens when I delete a class?

If annotations still use it, you choose: move them to another class, delete them, or cancel. YOLO label files hold class numbers, so they are renumbered to keep every label right.

### How do I start again without losing my annotations?

Open the folder and choose **Create new annotations**. The existing annotation folders and the project file are renamed, for example to `annotations_yolo_backup_1`. To go back, rename them again.

### Where are my annotations saved?

Inside your image folder, in a subfolder named after the format:

- `annotations_yolo/` for YOLO format
- `annotations_voc/` for Pascal VOC format
- `annotations_coco/` for COCO format

### How do I mark images with nothing to annotate?

Press `C`. The image then counts as finished and is included in COCO files with no annotations. Images you only opened are not added.

Every image entry in the COCO file has an `alchemyannotate_status`:

| Status | Meaning | Use for training |
|---|---|---|
| `has_boxes` | Annotated | Yes |
| `clean` | Checked, nothing to annotate | Yes, as a negative example |
| `draft` | Predictions nobody has approved | No |
| `todo` | Not checked yet | No |

### How do I review model predictions?

Use `File > Import COCO File` (`Ctrl+I`) or `File > Import YOLO Labels Folder`. The images become drafts. Correct or delete wrong boxes, then press `V` to approve the image. Use the filter to go through drafts or low-confidence boxes only.

The COCO file should list each image with its `file_name`, `width` and `height`, and give each annotation a `score`. Work in COCO format to keep the confidence values: YOLO and VOC files can't store them.

### How do I train on groups instead of subclasses?

Select a class, click **Set Group...** and enter a group such as `animal`. Then use `File > Export Training Data` and choose groups. Classes without a group keep their own name. Your working files always keep the subclasses.

### What about photos with a rotation tag?

Phones often store a photo sideways with a tag that tells other programs to turn it. AlchemyAnnotate shows and annotates the photo as stored, but training tools turn it, so the annotations would no longer fit. `File > Export Training Data` counts these photos and copies the photos without the tag by default. Train on the copies in the `images` folder of the export.

When you import labels made in another program for such photos, AlchemyAnnotate turns them to fit. It finds out from the file which way the labels were made, or asks you if the file doesn't tell.

### How do ignore regions affect training?

In COCO they are written as `iscrowd`. COCO evaluation skips them, but some trainers, including Detectron2, treat the area as background. To hide an area completely, export training data with **Copy the photos, with ignore regions painted over in grey**.

### Does it support polygons or segmentation masks?

Yes. AlchemyAnnotate supports both bounding box and polygon annotations. Polygons export as COCO segmentation fields and YOLOv8-seg format. Note: Pascal VOC does not support polygons — a warning is shown when switching to VOC if polygon data exists.

---

## License

This project is open source. See the LICENSE file for details.

---

## Contributing

Contributions are welcome. Please open an issue or submit a pull request on GitHub.
