"""Configuration module for openmiao."""

from openmiao.config.loader import load_config, get_config_path
from openmiao.config.schema import Config

__all__ = ["Config", "load_config", "get_config_path"]
