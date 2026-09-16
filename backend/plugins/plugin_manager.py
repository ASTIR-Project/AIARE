import importlib
import os
import glob
from typing import List, Any

# Assuming plugins register some Langchain Tools or similar actionable interfaces
class PluginManager:
    def __init__(self, plugin_dir: str = "backend/plugins"):
        self.plugin_dir = plugin_dir
        self.plugins = {}

    def load_plugins(self):
        """Dynamically load python files in the plugins directory."""
        if not os.path.exists(self.plugin_dir):
            os.makedirs(self.plugin_dir, exist_ok=True)
            
        search_path = os.path.join(self.plugin_dir, "[!_]*.py")
        plugin_files = glob.glob(search_path)
        
        for file_path in plugin_files:
            module_name = os.path.basename(file_path)[:-3] # strip .py
            
            # Do not attempt to load the manager itself as a plugin
            if module_name == "plugin_manager":
                continue
                
            # Convert backend/plugins/xyz.py -> backend.plugins.xyz
            # Handle both Windows \ and Unix / path separators
            full_module_name = file_path.replace("/", ".").replace("\\", ".")[:-3]
            try:
                module = importlib.import_module(full_module_name)
                if hasattr(module, "register"):
                    self.plugins[module_name] = module.register()
                    print(f"Loaded plugin: {module_name}")
            except Exception as e:
                print(f"Failed to load plugin {module_name}: {e}")

    def get_all_tools(self) -> List[Any]:
        """Aggregate all tools exposed by the loaded plugins."""
        tools = []
        for plugin in self.plugins.values():
            if isinstance(plugin, list):
                tools.extend(plugin)
            else:
                tools.append(plugin)
        return tools

# Global Singleton instance
plugin_manager = PluginManager()
