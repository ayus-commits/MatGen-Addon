"""Add-on preferences: API keys and where textures are saved.

Keys are stored in Blender's user preferences file in plain text, like other
add-ons do. Only enter keys on a machine you trust.
"""

import bpy
from bpy.props import FloatProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences

from .generation.providers import ProviderConfig
from .generation.providers import cloudflare as _cf
from .generation.providers import comfyui as _comfy
from .generation.providers import huggingface as _hf
from .generation.providers import openai as _openai


class MatGenPreferences(AddonPreferences):
    bl_idname = __package__

    output_dir: StringProperty(
        name="Texture Folder",
        description="Where generated textures are saved. Empty = a 'matgen_textures' folder "
        "next to the .blend file (or a temp folder if the file is unsaved)",
        subtype="DIR_PATH",
        default="",
    )
    hf_token: StringProperty(
        name="Access Token",
        description="Hugging Face access token (hf_...)",
        subtype="PASSWORD",
        default="",
    )
    hf_model: StringProperty(
        name="Model",
        description="Text-to-image model id on Hugging Face",
        default=_hf.DEFAULT_MODEL,
    )
    hf_inference_provider: StringProperty(
        name="Inference Provider",
        description="Which Hugging Face inference provider runs the model: "
        + ", ".join(_hf.SUPPORTED_PROVIDERS)
        + ". 'auto' picks the first one that serves the model, in the order set at "
        "huggingface.co/settings/inference-providers",
        default=_hf.DEFAULT_PROVIDER,
    )
    cf_account_id: StringProperty(
        name="Account ID",
        description="Your Cloudflare account ID (Cloudflare dashboard > Workers AI, or the URL after dash.cloudflare.com/)",
        default="",
    )
    cf_api_token: StringProperty(
        name="API Token",
        description="Cloudflare API token with Workers AI Read and Edit permissions",
        subtype="PASSWORD",
        default="",
    )
    cf_model: StringProperty(
        name="Model",
        description="Workers AI text-to-image model id",
        default=_cf.DEFAULT_MODEL,
    )
    cf_steps: IntProperty(
        name="Steps",
        description="Diffusion steps for FLUX.1 schnell. More steps can look better but use more of the free allowance",
        default=_cf.DEFAULT_STEPS,
        min=1,
        max=_cf.MAX_STEPS,
    )
    comfy_url: StringProperty(
        name="Server URL",
        description="Where ComfyUI is running. The default is ComfyUI's own default on this computer",
        default=_comfy.DEFAULT_URL,
    )
    comfy_checkpoint: StringProperty(
        name="Checkpoint",
        description="Checkpoint file for the built-in workflow, e.g. sd_xl_base_1.0.safetensors. "
        "Empty = the first one installed. Ignored when a custom workflow is set",
        default="",
    )
    comfy_workflow: StringProperty(
        name="Custom Workflow",
        description="Optional: a workflow exported from ComfyUI with Workflow > Export (API). "
        "Use %prompt%, %size%, %seed%, %steps%, %cfg%, %negative% as input values",
        subtype="FILE_PATH",
        default="",
    )
    comfy_steps: IntProperty(
        name="Steps", description="Sampling steps (fill %steps% in custom workflows)",
        default=_comfy.DEFAULT_STEPS, min=1, max=150,
    )
    comfy_cfg: FloatProperty(
        name="CFG", description="How closely to follow the prompt (fills %cfg% in custom workflows)",
        default=_comfy.DEFAULT_CFG, min=1.0, max=30.0,
    )
    openai_api_key: StringProperty(
        name="API Key",
        description="OpenAI API key (sk-...)",
        subtype="PASSWORD",
        default="",
    )
    openai_model: StringProperty(
        name="Model",
        description="OpenAI image model",
        default=_openai.DEFAULT_MODEL,
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "output_dir")

        box = layout.box()
        box.label(text="Hugging Face", icon="URL")
        box.prop(self, "hf_token")
        box.prop(self, "hf_model")
        box.prop(self, "hf_inference_provider")
        box.label(text="Options: " + ", ".join(_hf.SUPPORTED_PROVIDERS), icon="INFO")

        box = layout.box()
        box.label(text="Cloudflare Workers AI (free daily allowance)", icon="URL")
        box.prop(self, "cf_account_id")
        box.prop(self, "cf_api_token")
        box.prop(self, "cf_model")
        box.prop(self, "cf_steps")

        box = layout.box()
        box.label(text="ComfyUI (local, free)", icon="URL")
        box.prop(self, "comfy_url")
        box.prop(self, "comfy_workflow")
        sub = box.column()
        sub.active = not self.comfy_workflow  # the built-in workflow's settings
        sub.prop(self, "comfy_checkpoint")
        row = box.row(align=True)
        row.prop(self, "comfy_steps")
        row.prop(self, "comfy_cfg")

        box = layout.box()
        box.label(text="OpenAI", icon="URL")
        box.prop(self, "openai_api_key")
        box.prop(self, "openai_model")

        layout.label(text="Keys are stored in plain text in Blender's user preferences.", icon="INFO")


class _DefaultPrefs:
    """Stand-in used when the add-on is not enabled through Blender (e.g. tests)."""

    output_dir = ""
    hf_token = ""
    hf_model = _hf.DEFAULT_MODEL
    hf_inference_provider = _hf.DEFAULT_PROVIDER
    cf_account_id = ""
    cf_api_token = ""
    cf_model = _cf.DEFAULT_MODEL
    cf_steps = _cf.DEFAULT_STEPS
    comfy_url = _comfy.DEFAULT_URL
    comfy_checkpoint = ""
    comfy_workflow = ""
    comfy_steps = _comfy.DEFAULT_STEPS
    comfy_cfg = _comfy.DEFAULT_CFG
    openai_api_key = ""
    openai_model = _openai.DEFAULT_MODEL


def get_prefs(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else _DefaultPrefs()


def get_provider_config(prefs, provider_id: str) -> ProviderConfig:
    """Read plain values out of the prefs on the main thread (workers must not touch bpy)."""
    if provider_id == "huggingface":
        return ProviderConfig(
            api_key=prefs.hf_token.strip(),
            model=prefs.hf_model.strip(),
            inference_provider=prefs.hf_inference_provider.strip().lower(),
        )
    if provider_id == "cloudflare":
        return ProviderConfig(
            api_key=prefs.cf_api_token.strip(),
            model=prefs.cf_model.strip(),
            account_id=prefs.cf_account_id.strip(),
            steps=int(prefs.cf_steps),
        )
    if provider_id == "comfyui":
        workflow = prefs.comfy_workflow.strip()
        return ProviderConfig(
            base_url=prefs.comfy_url.strip(),
            model=prefs.comfy_checkpoint.strip(),
            workflow_path=bpy.path.abspath(workflow) if workflow else "",
            steps=int(prefs.comfy_steps),
            cfg=float(prefs.comfy_cfg),
        )
    if provider_id == "openai":
        return ProviderConfig(api_key=prefs.openai_api_key.strip(), model=prefs.openai_model.strip())
    return ProviderConfig()


def missing_settings(prefs, provider_id: str) -> str | None:
    """A short hint if the chosen provider still needs something in the preferences, else None."""
    config = get_provider_config(prefs, provider_id)
    if provider_id == "huggingface" and not config.api_key:
        return "Add your Hugging Face token in the add-on preferences."
    if provider_id == "cloudflare" and not (config.account_id and config.api_key):
        return "Add your Cloudflare account ID and API token in the add-on preferences."
    if provider_id == "openai" and not config.api_key:
        return "Add your OpenAI API key in the add-on preferences."
    return None


def register():
    bpy.utils.register_class(MatGenPreferences)


def unregister():
    bpy.utils.unregister_class(MatGenPreferences)
