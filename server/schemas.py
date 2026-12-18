"""Request and response bodies of the REST API (they also build the OpenAPI specification)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

DataType = Literal["video", "image", "audio", "text"]
DataTypeOrAuto = Literal["auto", "video", "image", "audio", "text"]
DatasetId = str        # a dataset id: lower-case letters, digits, '-' and '_' (train, sample and test still work)


class LoginRequest(BaseModel):
    username: str = Field(examples=["admin"])
    password: str = Field(examples=["********"])


Role = str            # any role that exists (built-in or custom); the server checks the name


class User(BaseModel):
    username: str
    role: Role
    full_name: Optional[str] = ""
    created: Optional[str] = None
    last_login: Optional[str] = None
    provider: str = "password"
    active: bool = True
    must_change_password: bool = False
    locked: bool = False
    email: str = ""
    job_title: str = ""
    organisation: str = ""
    bio: str = ""
    timezone: str = ""
    avatar_color: str = ""
    password_changed: str = ""
    prefs: dict = {}
    permissions: list[str] = []
    role_label: str = ""


class ProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(None, max_length=300)
    job_title: Optional[str] = Field(None, max_length=200)
    organisation: Optional[str] = Field(None, max_length=200)
    bio: Optional[str] = Field(None, max_length=1000)
    timezone: Optional[str] = Field(None, max_length=100)
    avatar_color: Optional[str] = None
    prefs: Optional[dict] = Field(None, description="theme (light/dark), accent, formats (default report formats), page_size")


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64, examples=["suhas"])
    password: str = Field(min_length=8, examples=["Str0ng-pass"])
    full_name: str = ""


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="seconds until the token expires")
    user: User


class NewRole(BaseModel):
    name: str = Field(min_length=2, max_length=32, examples=["auditor"], description="letters, numbers, '-' or '_'")
    label: str = Field("", max_length=40)
    description: str = Field("", max_length=300)
    permissions: list[str] = Field(examples=[["page.dashboard", "page.results"]])


class RoleUpdate(BaseModel):
    label: Optional[str] = Field(None, max_length=40)
    description: Optional[str] = Field(None, max_length=300)
    permissions: Optional[list[str]] = None


class NewUser(BaseModel):
    username: str = Field(examples=["analyst1"])
    password: str = Field(min_length=8, max_length=256, examples=["Str0ng-pass-123"])
    role: Role = "analyst"
    full_name: str = Field("", max_length=120)
    must_change_password: bool = Field(True, description="the user must choose their own password at first sign-in")


class UserUpdate(BaseModel):
    role: Optional[Role] = None
    full_name: Optional[str] = Field(None, max_length=120)
    active: Optional[bool] = Field(None, description="false switches the account off and ends its sessions")
    unlock: bool = Field(False, description="clear a lockout after wrong passwords")


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=8, max_length=256)
    must_change_password: bool = True


class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=80, examples=["Hackathon videos"],
                      description="shown in the app; the id is made from it in lower case (hackathon-videos)")
    data_type: Literal["auto", "video", "image", "audio", "text"] = Field(
        "auto", description="the kind of data it holds; 'auto' = a mix, detected from the file extensions")
    description: str = Field("", max_length=2000)
    tags: list[str] = Field(default_factory=list)
    purpose: Literal["train", "test"] = Field("train", description="what the data is for: 'train' (used to train detectors) or "
                                              "'test' (used for predictions and projects). Train data is not offered "
                                              "for testing, and test data is not offered for training")
    id: Optional[str] = Field(None, description="optional: choose the id yourself (lower case)",
                              examples=["hackathon-videos"])


class DatasetUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    data_type: Optional[Literal["auto", "video", "image", "audio", "text"]] = None
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    purpose: Optional[Literal["train", "test"]] = None


class TrainingRequest(BaseModel):
    data_type: DataType = Field("video", description="which kind of data the detector is for")
    datasets: list[str] = Field(default_factory=list, description="ids of the datasets to train on (GET /datasets). "
                                "Their labelled real and AI-generated files are combined; duplicates are removed",
                                examples=[["hackathon-videos"]])
    dataset: Optional[str] = Field(None, description="old name for a single dataset (train, sample or any id); "
                                   "use 'datasets'")
    max_per_class: Optional[int] = Field(None, ge=1, description="partial set: use at most this many real and this "
                                         "many AI-generated files (chosen at random, the same every time). "
                                         "Leave empty to use every file")
    pretrained_model: Optional[str] = Field(None, description="model id from GET /models, 'none' for forensic "
                                            "measurements only, or empty for the data type's default",
                                            examples=["clip-vit-base-patch32"])
    model_source: Literal["auto", "local", "online"] = Field("auto", description="local = the downloaded copy "
                                                             "(works offline); online = load from Hugging Face; "
                                                             "auto = local copy if there is one")
    if_model_fails: Literal["stop", "continue"] = Field(
        "continue", description="continue = if the pretrained model cannot be loaded, train on the forensic measurements "
                                "only and say so clearly (default, so a download problem never blocks training); "
                                "stop = do not train without it")
    robustness_check: bool = Field(False, description="also test how the model copes with compression, "
                                   "resizing and noise (video and image only; takes longer)")

    def dataset_ids(self) -> list[str]:
        ids = [d.strip().lower() for d in (self.datasets or []) if d and d.strip()]
        if not ids and self.dataset:
            ids = [self.dataset.strip().lower()]
        return list(dict.fromkeys(ids))


class ModelAccessUpdate(BaseModel):
    endpoint: Optional[str] = Field(None, description="a Hugging Face mirror, empty = huggingface.co")
    proxy: Optional[str] = Field(None, description="web proxy for downloads, for example http://proxy:8080")
    timeout_seconds: Optional[int] = Field(None, ge=5, le=600)
    tokens: dict[str, str] = Field(default_factory=dict, description="scope -> token to save ('' removes it). "
                                   "Scopes: default, video, image, audio, text, or model:<model id>")
    token_env: dict[str, str] = Field(default_factory=dict, description="scope -> name of the environment variable "
                                      "that holds the token")


class ModelAccessTest(BaseModel):
    model_id: Optional[str] = Field(None, description="also check that this model can be reached")
    data_type: Optional[DataType] = None


class TrainingGuidanceUpdate(BaseModel):
    recommended_files_per_class: Optional[int] = Field(None, ge=2, le=100000)
    min_files_per_class_warn: Optional[int] = Field(None, ge=1, le=100000)
    large_dataset_files: Optional[int] = Field(None, ge=10, le=10000000)
    large_dataset_gb: Optional[float] = Field(None, gt=0, le=100000)
    partial_default_per_class: Optional[int] = Field(None, ge=1, le=100000)
    folder_auto_partial: Optional[bool] = Field(None, description="a very large FOLDER is added as a partial set automatically")
    zip_prompt_mb: Optional[int] = Field(None, ge=1, le=10000000, description="a ZIP bigger than this (MB) asks: extract everything or a partial set")
    folder_partial_per_class: Optional[int] = Field(None, ge=1, le=100000, description="files per class picked from a very large folder (default 100)")


ReportFormat = Literal["pdf", "docx", "pptx", "xlsx", "csv"]


class PredictionRequest(BaseModel):
    source: Literal["datasets", "test", "sample", "folder", "project"] = Field(
        "datasets", description="datasets = score every file of the datasets listed in 'datasets'; folder = a folder on "
                                "the server computer (admin only); project = the files of project_id; test and sample = "
                                "the datasets of those names from earlier versions")
    datasets: list[str] = Field(default_factory=list, description="dataset ids to score (source=datasets)",
                                examples=[["hackathon-test"]])
    data_types: list[DataType] = Field(default_factory=list, description="only score these kinds of files; "
                                       "empty = every supported kind")
    folder: Optional[str] = Field(None, description="only for source=folder", examples=["D:/new_videos"])
    project_id: Optional[str] = Field(None, description="put the run (and its report) in this project")
    report_formats: Optional[list[ReportFormat]] = Field(
        None, description="report formats to export after the run; empty list = no report; "
                          "leave out for the defaults in configs/server.json")


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=80, examples=["Hackathon test set"])
    description: str = Field("", max_length=2000)
    data_type: Literal["auto", "video", "image", "audio", "text"] = "auto"
    tags: list[str] = Field(default_factory=list, examples=[["hackathon", "videos"]])


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    description: Optional[str] = None
    data_type: Optional[Literal["auto", "video", "image", "audio", "text"]] = None
    tags: Optional[list[str]] = None


class ProjectImport(BaseModel):
    source: Literal["test", "sample", "path", "dataset"] = Field(
        description="dataset = copy the raw files of the dataset in 'dataset'; test/sample = the datasets of those "
                    "names; path = a ZIP, folder or file on the server computer (admin only, Windows or Linux path)")
    dataset: Optional[str] = Field(None, description="dataset id for source=dataset")
    path: Optional[str] = Field(None, examples=["D:/hackathon/test_videos"])


class ReportRequest(BaseModel):
    run_id: str
    formats: list[ReportFormat] = Field(examples=[["pdf", "pptx", "xlsx"]])
    title: Optional[str] = None


class ModelImport(BaseModel):
    folder: Optional[str] = Field(None, description="folder on the server computer that holds config.json and the "
                                  "weights; leave empty to copy it from the Hugging Face cache",
                        examples=["C:/Users/me/Downloads/clip-vit-base-patch32"])


class LocalModel(BaseModel):
    folder: str = Field(description="folder on the computer that runs the app, with config.json and the weights",
                        examples=["C:/Users/me/Downloads/models/clip-vit-base-patch32"])
    id: Optional[str] = Field(None, description="short id for the list (default: the folder name)")
    label: Optional[str] = None
    family: Optional[str] = Field(None, description="model family id from GET /models/families (default: read from config.json)",
                                  examples=["resnet"])
    data_types: Optional[list[DataType]] = None
    mode: Literal["link", "copy"] = Field("link", description="link = use the folder where it is (nothing copied or deleted); copy = copy it into model_store")
    default: bool = Field(False, description="use it by default for its data types")


class LocalScan(BaseModel):
    folder: str = Field(description="a folder that holds one or more model folders", examples=["C:/Users/me/Downloads/models"])


class CustomModel(BaseModel):
    id: str = Field(examples=["clip-vit-base-patch32-laion"])
    label: str
    family: str = Field(description="model family id from GET /models/families", examples=["clip", "resnet", "vit"])
    repo: str = Field(description="Hugging Face model id", examples=["laion/CLIP-ViT-B-32-laion2B-s34B-b79K"])
    data_types: Optional[list[DataType]] = Field(None, description="default: the data types of the family")
    approx_size_mb: Optional[int] = None


class ModelFamily(BaseModel):
    id: str = Field(min_length=1, max_length=40, examples=["siglip"])
    label: str = Field(min_length=1, max_length=80, examples=["SigLIP"])
    plugin: Literal["clip_embedding", "audio_embedding", "text_perplexity"] = Field(
        description="what the app does with models of this family: clip_embedding = frozen image fingerprint "
                    "(video, image), audio_embedding = frozen speech fingerprint (audio), text_perplexity = language "
                    "model predictability (text)")
    model_types: list[str] = Field(default_factory=list, description="model_type values from config.json that belong "
                                   "to this family (used to recognise folders)", examples=[["siglip", "siglip_vision_model"]])
    data_types: Optional[list[DataType]] = None


class Job(BaseModel):
    id: str
    kind: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    params: dict
    user: str
    created: str
    started: Optional[str] = None
    finished: Optional[str] = None
    progress: float = 0.0
    step: Optional[str] = None
    error: Optional[str] = None
    result: dict = {}
    data_type: Optional[str] = Field(None, description="what the job works on: video, image, audio, text or mixed (none for model downloads and report exports)")


class Message(BaseModel):
    message: str
