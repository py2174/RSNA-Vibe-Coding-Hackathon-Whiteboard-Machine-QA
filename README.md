# Whiteboard Machine QA

A whiteboard for machine QA reports: a Django web app for linear accelerator/CT/MRI/HDR QA in a radiation oncology
department. It analyses the QA images of each machine with [pylinac](https://github.com/jrkerns/pylinac),
grades the results against per-machine tolerance templates, and combines the other QA results into one PDF report
that a physicist finalizes and approves.

## Demo

**[Demo page](https://py2174.github.io/RSNA-Vibe-Coding-Hackathon-Whiteboard-Machine-QA/)**: a 1½-minute walkthrough video, screenshots and a sample report.

[![Watch the walkthrough](docs/demo-poster.png)](https://py2174.github.io/RSNA-Vibe-Coding-Hackathon-Whiteboard-Machine-QA/)

## Features

- **Perform Image QA**: one button reads the newest QA images in the machine's folders and runs every test:
  field size, flatness and symmetry; picket fence at four gantry angles; dose rate/gantry speed and MLC speed (VMAT);
  MV and kV imaging (SNC phantoms); CBCT (CatPhan 604). Each run is saved with a PDF report.
- **Tolerance templates** per machine, QA type and test. A result passes within baseline ± Warn, gives a
  warning up to ± Fail, and fails beyond. CBCT HU checks can use the clinic's reference HU per insert.
- **Upload QA Files**: add Excel (converted to PDF with Microsoft Excel), PDF or image QA records.
- **Finalize QA Report**: choose and order the month's documents, add comments, and combine them into one PDF.
  The first page summarizes the results, the comments, and who approved the report and when.
- **Review QA Reports**: approve or unapprove finalized reports (needs the *Can approve QA reports* permission).
- **Django admin** for users, sites, machines (with their image and CBCT folders) and QA types.

## Screenshots

| ![Perform Image QA](docs/images/01_image_qa.png) |
|:--:|
| *Perform Image QA* |

| ![Image QA report, summary page](docs/images/20_run_summary.png) |
|:--:|
| *Image QA report, summary page* |

| ![CBCT analysis page (pylinac)](docs/images/21_cbct_head.png) |
|:--:|
| *CBCT analysis page (pylinac)* |

| ![Finalize QA Report](docs/images/04_finalize.png) |
|:--:|
| *Finalize QA Report* |

| ![Comments for the report's first page](docs/images/05_dialog_crop.png) |
|:--:|
| *Comments for the report's first page* |

| ![First page of a finalized monthly report](docs/images/23_finalized_cover.png) |
|:--:|
| *First page of a finalized monthly report* |

| ![Review QA Reports](docs/images/06_review.png) |
|:--:|
| *Review QA Reports* |

| ![Tolerance Templates](docs/images/07_tolerance_list.png) |
|:--:|
| *Tolerance Templates* |

| ![Editing a tolerance template](docs/images/08_tolerance_editor.png) |
|:--:|
| *Editing a tolerance template* |

## Setup (Windows)

```powershell
py -3.13 -m venv env313
.\env313\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # then set SECRET_KEY
.\env313\Scripts\python.exe manage.py migrate
.\env313\Scripts\python.exe manage.py createsuperuser
.\env313\Scripts\python.exe manage.py runserver
```

Then open http://127.0.0.1:8000/admin/ to add sites, machines (with their image and CBCT folders) and QA types,
and http://127.0.0.1:8000/machine_qa.html to run QA.

- Excel uploads need Microsoft Excel on the server (pywin32). PDF and image uploads work without it.
- Reports are saved in the `reports` folder and downloaded through the app (login required).
- Before using it beyond a test machine: set `DJANGO_DEBUG=False`, a real `SECRET_KEY`, and `ALLOWED_HOSTS`.

## Built with

Python 3.13, Django 5.2 LTS, pylinac 3.50, reportlab, pypdf. The page layout is based on the
[Argon Dashboard Django](https://github.com/app-generator/django-argon-dashboard) template (MIT, see LICENSE.md).
