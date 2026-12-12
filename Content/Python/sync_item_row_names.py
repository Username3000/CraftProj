"""Synchronize item Blueprint defaults with the project's item data table."""

import json

import unreal


TABLE_PATH = "/Game/Root/Data/DT_Items"
BASE_BLUEPRINT_PATH = "/Game/Root/Blueprints/B_BaseObject"
ROW_PROPERTY = "RowItemName"
MENU_LABEL = "Sync Item Row Names"
MENU_PATH = "LevelEditor.MainMenu.Tools"
MENU_ENTRY = "CraftProject.SyncItemRowNames"


def _read_assignments(table, base_class):
    row_key = table.get_editor_property("import_key_field") or "Name"
    rows = json.loads(table.export_to_json_string())
    row_names = {str(name) for name in table.get_row_names()}
    if {row.get(row_key) for row in rows} != row_names:
        raise RuntimeError("Could not identify all row names in DT_Items.")

    assignments = {}
    for row in rows:
        row_name = row[row_key]
        class_path = row.get("ItemClass")
        if not class_path or class_path == "None":
            raise RuntimeError(f"DT_Items row '{row_name}' has no ItemClass.")

        if "'" in class_path:
            class_path = class_path.split("'")[1]
        item_class = unreal.load_class(None, class_path)
        if (not item_class or item_class == base_class
                or not unreal.MathLibrary.class_is_child_of(item_class, base_class)):
            raise RuntimeError(f"DT_Items row '{row_name}' must reference a child of B_BaseObject.")

        blueprint, has_blueprint = unreal.BlueprintEditorLibrary.get_blueprint_for_class(item_class)
        if not has_blueprint:
            raise RuntimeError(f"DT_Items row '{row_name}' must reference a Blueprint class.")

        asset_path = blueprint.get_path_name()
        if asset_path in assignments:
            previous_row = assignments[asset_path][0]
            raise RuntimeError(
                f"Rows '{previous_row}' and '{row_name}' both reference {asset_path}."
            )

        defaults = unreal.get_default_object(item_class)
        if not isinstance(defaults.get_editor_property(ROW_PROPERTY), unreal.Name):
            raise RuntimeError(f"{asset_path} must have a Name property called {ROW_PROPERTY}.")
        assignments[asset_path] = (row_name, blueprint, defaults)

    return assignments


def _inheritance_depth(blueprint, base_class):
    parent_class = unreal.BlueprintEditorLibrary.get_blueprint_parent_class(blueprint)
    depth = 1
    while parent_class and parent_class != base_class:
        parent_blueprint, has_blueprint = unreal.BlueprintEditorLibrary.get_blueprint_for_class(parent_class)
        if not has_blueprint:
            break
        parent_class = unreal.BlueprintEditorLibrary.get_blueprint_parent_class(parent_blueprint)
        depth += 1
    return depth


def sync():
    table = unreal.load_asset(TABLE_PATH)
    if not isinstance(table, unreal.DataTable):
        raise RuntimeError(f"Data table not found at {TABLE_PATH}.")

    assets = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    base_class = assets.load_blueprint_class(BASE_BLUEPRINT_PATH)
    if not base_class:
        raise RuntimeError(f"Base Blueprint not found at {BASE_BLUEPRINT_PATH}.")

    assignments = _read_assignments(table, base_class)
    ordered = sorted(assignments.items(), key=lambda entry: _inheritance_depth(entry[1][1], base_class))
    dirty_packages = {
        package.get_path_name()
        for package in unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()
    }
    saved = unchanged = 0
    problems = []

    with unreal.ScopedEditorTransaction(MENU_LABEL):
        for asset_path, (row_name, blueprint, defaults) in ordered:
            previous_value = defaults.get_editor_property(ROW_PROPERTY)
            row_value = unreal.Name(row_name)
            if previous_value == row_value:
                unchanged += 1
                continue

            package_path = asset_path.split(".", 1)[0]
            if package_path in dirty_packages:
                problems.append(f"{asset_path} has unsaved edits. Save it and run the tool again.")
                continue

            blueprint.modify()
            defaults.modify()
            defaults.set_editor_property(ROW_PROPERTY, row_value)
            if not assets.save_loaded_asset(blueprint, only_if_is_dirty=False):
                defaults.set_editor_property(ROW_PROPERTY, previous_value)
                problems.append(f"Could not save {asset_path}.")
                continue

            saved += 1
            unreal.log(f"{asset_path}: {ROW_PROPERTY} = {row_name}")

    summary = f"DT_Items: {saved} updated, {unchanged} already correct, {len(problems)} skipped."
    unreal.log(summary)
    for problem in problems:
        unreal.log_warning(problem)
    return "\n".join([summary, *problems]), bool(problems)


def run_from_menu():
    try:
        message, has_problems = sync()
        category = unreal.AppMsgCategory.WARNING if has_problems else unreal.AppMsgCategory.INFO
    except Exception as error:
        message = str(error)
        category = unreal.AppMsgCategory.ERROR
        unreal.log_error(message)
    unreal.EditorDialog.show_message(MENU_LABEL, message, unreal.AppMsgType.OK, message_category=category)


def register_menu():
    menus = unreal.ToolMenus.get()
    menu = menus.extend_menu(MENU_PATH)
    menus.remove_entry(MENU_PATH, "CraftProject", MENU_ENTRY)
    menu.add_section("CraftProject", "Craft Project")

    entry = unreal.ToolMenuEntry(name=MENU_ENTRY, type=unreal.MultiBlockType.MENU_ENTRY)
    entry.set_label(MENU_LABEL)
    entry.set_tool_tip("Set the item Blueprint defaults from the row names in DT_Items.")
    entry.set_string_command(
        unreal.ToolMenuStringCommandType.PYTHON, "",
        "import sync_item_row_names; sync_item_row_names.run_from_menu()",
    )
    menu.add_menu_entry("CraftProject", entry)
    menus.refresh_all_widgets()
