# Model licence review (facts only — no distribution decision)

Status: **review notes for the Owner; no decision taken, tracked files unchanged.** Not legal advice.

* Tracked artifact: `yolo11n_ncnn_model/` (`model.ncnn.bin` ~10 MB, `model.ncnn.param`, `metadata.yaml`, `model_ncnn.py`).
* `metadata.yaml` states: author Ultralytics, YOLO11n trained on COCO, Ultralytics version 8.4.77, **license AGPL-3.0**, https://ultralytics.com/license.
* The runtime also imports the `ultralytics` Python package (AGPL-3.0 unless an Ultralytics Enterprise licence is held).
* AGPL-3.0 obligations are triggered by distribution / network use of covered work; whether this project (private research robot vs public repository) triggers them depends on how the repository and robot software are shared.
* The COCO dataset annotations are CC BY 4.0; image licences vary.
* Open questions for the Owner: repository visibility (public/private); whether the model stays in git, moves to a release asset or is fetched by script; whether a commercial/Enterprise licence or a different detector is wanted.
* Technical note: `.gitattributes` marks the model files binary / `-text`, so line-ending normalisation cannot alter them.
