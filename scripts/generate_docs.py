#!/usr/bin/env python3
"""Generate configuration documentation and JSON schema from Pydantic models.

This script generates both config_schema.json and SETTINGS.md from the Pydantic models,
ensuring they stay perfectly in sync. The models are the single source of truth.

Usage:
    python scripts/generate_docs.py
    
Exit codes:
    0: Success - all fields have documentation
    1: Failure - one or more fields missing description
"""

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# Ensure the repo root is on sys.path so `dao` package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dao.prog.config.versions.v3 import ConfigurationV3

# Icon mapping for x-icon values
ICON_MAP = {
    'battery-charging': '🔋',
    'solar-panel': '☀️',
    'car-electric': '🚗',
    'heat-pump': '🌡️',
    'water-boiler': '💧',
    'washing-machine': '🧺',
    'database': '💾',
    'currency-eur': '💰',
    'transmission-tower': '⚡',
    'chart-line': '📈',
    'bell': '🔔',
    'database-clock': '⏰',
    'view-dashboard': '📊',
    'chart-bar': '📉',
    'clock-outline': '🕐',
    'lightning-bolt': '⚡',
    'home-assistant': '🏠',
    'weather-partly-cloudy': '⛅',
    'weather': '⛅',
}


def find_discriminated_unions(schema: dict[str, Any]) -> dict[str, dict]:
    """Scan a JSON schema for discriminated unions.

    Returns a mapping from every branch def-name to its union context::

        {
            "BoilerEnabled": {
                "discriminator_property": "boiler present",
                "branches": [
                    {"value": "True",  "def_name": "BoilerEnabled",  "is_primary": True},
                    {"value": "False", "def_name": "BoilerDisabled", "is_primary": False},
                ],
                "is_primary": True,
            },
            "BoilerDisabled": { ... same branches list ..., "is_primary": False },
        }

    A branch is considered *primary* when it contains more than just the
    discriminator field (i.e. it is the "enabled" / full-config variant).
    """
    defs = schema.get("$defs", {})
    result: dict[str, dict] = {}

    def _scan_field(field_schema: dict) -> None:
        for sub in field_schema.get("anyOf", []):
            if "discriminator" not in sub or "oneOf" not in sub:
                continue
            disc_prop = sub["discriminator"]["propertyName"]
            mapping = sub["discriminator"].get("mapping", {})

            branches = []
            for disc_value, ref_path in mapping.items():
                def_name = ref_path.split("/")[-1]
                n_props = len(defs.get(def_name, {}).get("properties", {}))
                branches.append(
                    {"value": disc_value, "def_name": def_name, "is_primary": n_props > 1}
                )

            for branch in branches:
                result[branch["def_name"]] = {
                    "discriminator_property": disc_prop,
                    "branches": branches,
                    "is_primary": branch["is_primary"],
                }

    for field_schema in schema.get("properties", {}).values():
        _scan_field(field_schema)
    for def_schema in defs.values():
        for field_schema in def_schema.get("properties", {}).values():
            _scan_field(field_schema)

    return result


def generate_markdown_from_schema(
    schema: dict[str, Any],
    title_prefix: str = "",
    defs: dict[str, Any] = None,
    union_context: dict | None = None,
    model_name: str | None = None,
) -> tuple[str, list[str]]:
    """Generate markdown documentation from a JSON schema.
    
    Args:
        schema: The JSON schema dictionary
        title_prefix: Prefix for markdown headers (e.g., "##" or "###")
        defs: The $defs dictionary for resolving references
        union_context: Optional discriminator-union metadata from
            find_discriminated_unions(), used to render a conditional note and
            annotate the discriminator field in the table.
        model_name: Definition name to use when the schema has no title.
        
    Returns:
        Tuple of (markdown_string, validation_errors)
    """
    validation_errors = []
    lines = []
    defs = defs or {}
    
    # Get model title and description
    model_title = schema.get('title') or model_name or schema.get('type', 'Configuration')
    model_desc = schema.get('description', '')
    
    # Get extension fields
    x_icon = schema.get('x-icon', '')
    x_help = schema.get('x-help', '')
    x_docs_url = schema.get('x-docs-url', '')
    
    if title_prefix:
        # Add icon if available
        icon_emoji = ICON_MAP.get(x_icon, '')
        title_line = f"{title_prefix}{icon_emoji} {model_title}" if icon_emoji else f"{title_prefix}{model_title}"
        lines.append(title_line)
        lines.append("")
        
        # Add short description
        if model_desc:
            lines.append(f"_{model_desc}_")
            lines.append("")
        
        # Add detailed help if available
        if x_help:
            lines.append(x_help)
            lines.append("")
        
        # Add external docs link if available
        if x_docs_url:
            lines.append(f"📚 [**View detailed documentation →**]({x_docs_url})")
            lines.append("")

    # Render discriminated-union context note
    if union_context:
        disc_prop = union_context["discriminator_property"]
        branches = union_context["branches"]
        lines.append(
            f"> **Conditional configuration** — the `{disc_prop}` field acts as a "
            f"discriminator that selects which variant is active:"
        )
        lines.append(">")
        for branch in branches:
            def_name = branch["def_name"]
            variant_schema = (defs or {}).get(def_name, {})
            variant_desc = variant_schema.get("description", def_name)
            lines.append(
                f"> - `{disc_prop}: {branch['value'].lower()}` — {variant_desc}"
            )
        lines.append("")

    # Get properties
    properties = schema.get('properties', {})
    required = set(schema.get('required', []))
    
    if not properties:
        lines.append("*No configuration fields.*")
        lines.append("")
        return "\n".join(lines), validation_errors
    
    # Create table header
    lines.append("| Field | Type | Required | Default | Description |")
    lines.append("|-------|------|----------|---------|-------------|")
    
    for field_name, field_schema in properties.items():
        # Extract field info from JSON schema
        field_type = get_type_from_schema(field_schema, defs)
        is_required = field_name in required
        description = field_schema.get('description', '')
        
        # Validate description exists (use title as fallback for SecretStr/FlexValue internal fields)
        if not description:
            title = field_schema.get('title', '')
            if title:
                # For internal model fields like SecretStr.secret_key, use title
                description = title
            else:
                validation_errors.append(f"ERROR: {model_title}.{field_name} - Missing description")
                description = "MISSING DESCRIPTION"
        
        # Enhance description with extension fields
        x_unit = field_schema.get('x-unit', '')
        x_validation_hint = field_schema.get('x-validation-hint', '')
        
        # Add unit to description
        if x_unit:
            description = f"{description} (Unit: `{x_unit}`)"
        
        # Add validation hint
        if x_validation_hint:
            description = f"{description} _{x_validation_hint}_"
        
        # Append enum options to description if present
        if 'enum' in field_schema:
            enum_values = field_schema['enum']
            enum_str = ', '.join(f'`{v}`' for v in enum_values)
            description = f"{description}. Options: {enum_str}"
        
        # Format required column
        required_mark = "Yes" if is_required else "No"

        # Discriminator field: show the const value it must hold instead of a
        # misleading default, and mark its role clearly.
        disc_prop = union_context["discriminator_property"] if union_context else None
        if union_context and field_name == disc_prop:
            # Find the const value this branch locks the field to
            const_val = field_schema.get("const")
            const_str = str(const_val).lower() if const_val is not None else "?"
            required_mark = "Discriminator"
            default = f"`{const_str}`"
        else:
            # Get default value for all field types
            default = get_default_from_schema(field_schema, is_required, defs)
        lines.append(f"| `{field_name}` | {field_type} | {required_mark} | {default} | {description} |")

    
    lines.append("")
    
    # Add field details section if any fields have x-help
    fields_with_help = [(name, props) for name, props in properties.items() if props.get('x-help')]
    if fields_with_help:
        lines.append("<details>")
        lines.append("<summary><b>📖 Field Details</b> (click to expand)</summary>")
        lines.append("")
        for field_name, field_props in fields_with_help:
            x_help = field_props.get('x-help', '')
            lines.append(f"**`{field_name}`**")
            lines.append("")
            lines.append(x_help)
            lines.append("")
        lines.append("</details>")
        lines.append("")
    
    return "\n".join(lines), validation_errors


def get_type_from_schema(field_schema: dict[str, Any], defs: dict[str, Any]) -> str:
    """Extract human-readable type description from JSON schema."""
    # Handle $ref
    if '$ref' in field_schema:
        ref_path = field_schema['$ref'].split('/')[-1]
        anchor = ref_path.lower()
        return f"[{ref_path}](#{anchor})"
    
    # Handle anyOf (used for Optional types and unions)
    if 'anyOf' in field_schema:
        types = []
        has_null = False
        for sub_schema in field_schema['anyOf']:
            if sub_schema.get('type') == 'null':
                has_null = True
            else:
                types.append(get_type_from_schema(sub_schema, defs))
        # Use 'or' for readability instead of pipe which breaks markdown tables
        if len(types) > 1:
            type_str = " or ".join(types)
        else:
            type_str = types[0] if types else "unknown"
        return f"{type_str} (optional)" if has_null else type_str
    
    # Handle arrays
    if field_schema.get('type') == 'array':
        item_type = get_type_from_schema(field_schema.get('items', {}), defs)
        return f"list[{item_type}]"
    
    # Handle basic types
    json_type = field_schema.get('type', 'unknown')
    type_map = {
        'string': 'string',
        'integer': 'integer',
        'number': 'number',
        'boolean': 'boolean',
        'object': 'object',
        'null': 'null',
    }
    
    return type_map.get(json_type, json_type)


def get_default_from_schema(field_schema: dict[str, Any], is_required: bool, defs: dict[str, Any]) -> str:
    """Extract default value representation from JSON schema."""
    if is_required:
        return "—"
    
    # Check if default is specified
    if 'default' not in field_schema:
        # Model references (not Optional) → uses default_factory, can omit but NOT set to null
        if '$ref' in field_schema:
            return "_See nested fields_"
        
        # Union types with model refs → may have default_factory
        if 'anyOf' in field_schema:
            for sub_schema in field_schema['anyOf']:
                if '$ref' in sub_schema:
                    # If it's Optional[ModelType], can be null
                    if any(s.get('type') == 'null' for s in field_schema['anyOf']):
                        return "`null`"
                    # Otherwise, has default_factory
                    return "_See nested fields_"
        
        # Simple types without default → defaults to None/null
        return "`null`"
    
    default = field_schema['default']
    
    if default is None:
        return "`null`"
    if isinstance(default, str):
        return f'`"{default}"`'
    if isinstance(default, bool):
        return f"`{str(default).lower()}`"
    if isinstance(default, (int, float)):
        return f"`{default}`"
    if isinstance(default, list):
        return "`[]`" if not default else f"`{default}`"
    if isinstance(default, dict):
        return "`{{}}`" if not default else f"`{default}`"
    
    return f"`{default}`"


def _title_from_name(name: str) -> str:
    """Derive a title from a field name/alias the same way Pydantic does for plain fields.

    Replaces underscores, hyphens, and spaces with a single space, then title-cases.
    Examples::

        "upper limit"    -> "Upper Limit"
        "api_token"      -> "Api Token"
        "entsoe-api-key" -> "Entsoe Api Key"
    """
    import re as _re
    return _re.sub(r'[-_ ]+', ' ', name).title()


def _inject_missing_titles(schema: dict[str, Any]) -> None:
    """Add ``title`` to every schema property that is currently missing one.

    Pydantic omits ``title`` on fields whose type is a ``$ref`` (model reference)
    because the referenced definition already carries a title.  For documentation
    and UI purposes we want each field to have an explicit title regardless,
    derived from the field name using the same algorithm Pydantic uses for plain
    fields.

    Mutates *schema* in place.
    """
    def process_properties(properties: dict[str, Any]) -> None:
        for field_name, field_schema in properties.items():
            if 'title' not in field_schema:
                field_schema['title'] = _title_from_name(field_name)

    if 'properties' in schema:
        process_properties(schema['properties'])

    for _def_schema in schema.get('$defs', {}).values():
        if 'properties' in _def_schema:
            process_properties(_def_schema['properties'])


def main():
    """Generate both JSON schema and markdown documentation."""
    script_dir = Path(__file__).parent
    repo_root = script_dir.parent
    
    # Step 1: Generate JSON Schema
    print("Generating JSON schema from Pydantic models...")
    schema_path = repo_root / 'config_schema.json'
    
    schema = ConfigurationV3.model_json_schema(
        mode='serialization',
        by_alias=True,
    )
    
    # Inject titles for $ref-based fields that Pydantic leaves title-less
    _inject_missing_titles(schema)

    # Add metadata
    schema['$schema'] = 'http://json-schema.org/draft-07/schema#'
    schema['title'] = 'Day Ahead Optimizer Configuration'
    schema['description'] = (
        'Configuration schema for the Day Ahead Optimizer Home Assistant add-on. '
        'This schema defines all available configuration options including battery settings, '
        'solar panels, pricing, scheduler, graphics, and more.'
    )
    
    # Save schema
    with open(schema_path, 'w', encoding='utf-8') as f:
        json.dump(schema, f, indent=2, ensure_ascii=False)
    
    print(f"Schema saved to: {schema_path}")
    print(f"Schema contains {len(schema.get('properties', {}))} top-level properties")
    print(f"Definitions: {len(schema.get('$defs', {}))} models defined")
    print()
    
    # Step 2: Generate Markdown Documentation
    print("Generating SETTINGS.md from JSON schema...")
    
    # Track all validation errors
    all_errors = []
    
    # Get all definitions
    defs = schema.get('$defs', {})

    # Detect discriminated unions — used to suppress trivial branches and enrich docs
    discriminated_unions = find_discriminated_unions(schema)

    # Organize models by x-ui-group, skipping trivial (non-primary) union branches.
    # Trivial branches (e.g. BoilerDisabled) are documented inline in the primary branch.
    # Structure: {x-ui-group: [(x_order, model_name, model_schema)]}
    grouped_models = defaultdict(list)
    for model_name, model_schema in defs.items():
        union_info = discriminated_unions.get(model_name)
        if union_info and not union_info["is_primary"]:
            continue  # skip — will be mentioned in the primary branch's note
        x_ui_group = model_schema.get('x-ui-group', 'Other')
        x_order = model_schema.get('x-order', 999)
        grouped_models[x_ui_group].append((x_order, model_name, model_schema))
    
    # Sort models within each group by x-order
    for group_name in grouped_models:
        grouped_models[group_name].sort()  # Sort by x-order
    
    # Generate markdown
    lines = []
    
    # Header
    lines.append("# Day Ahead Optimizer - Configuration Settings")
    lines.append("")
    lines.append("<!-- Generated by scripts/generate_docs.py from the configuration models. -->")
    lines.append("")
    lines.append(f"📋 **Configuration Version:** `{schema.get('properties', {}).get('config_version', {}).get('default', '0')}`")
    lines.append("")
    # Table of Contents
    lines.append("## 📑 Table of Contents")
    lines.append("")
    
    # Add quick reference section
    lines.append("- [Quick Reference](#quick-reference)")
    lines.append("- [Top-level Settings](#top-level-settings)")
    lines.append("")
    
    # Sort groups by minimum x-order of models in the group
    sorted_groups = sorted(
        grouped_models.items(),
        key=lambda item: min(order for order, _, _ in item[1])
    )
    
    # Add groups to TOC
    for group_name, models in sorted_groups:
        group_anchor = group_name.lower().replace(' ', '-').replace('&', 'and')
        lines.append(f"- [{group_name}](#{group_anchor})")
        
        for _order, model_name, model_schema in models:
            model_anchor = model_name.lower().replace(' ', '-')
            icon = ICON_MAP.get(model_schema.get('x-icon', ''), '')
            icon_str = f"{icon} " if icon else ""
            label = model_schema.get('title') or model_name
            lines.append(f"  - [{icon_str}{label}](#{model_anchor})")
    
    lines.append("")
    lines.append("---")
    lines.append("")
    
    # Quick Reference section
    lines.append("## Quick Reference")
    lines.append("")
    lines.append("### Legend")
    lines.append("")
    lines.append("| Symbol | Meaning |")
    lines.append("|--------|---------|")
    lines.append("| 📖 | Field has detailed help text (expand for details) |")
    lines.append("| 📚 | External documentation available |")
    lines.append("")
    
    lines.append("### Required vs Optional")
    lines.append("")
    lines.append("| Value | Meaning |")
    lines.append("|-------|---------|")
    lines.append("| Yes | Required field - must be provided in configuration |")
    lines.append("| No | Optional field |")
    lines.append("")
    
    lines.append("### Default Values")
    lines.append("")
    lines.append("| Value | Meaning |")
    lines.append("|-------|---------|")
    lines.append("| `—` | No default (required field) |")
    lines.append("| `null` | Optional, defaults to null/none |")
    lines.append("| `value` | Optional with this default value |")
    lines.append("")
    
    lines.append("---")
    lines.append("")
    
    lines.append("## Top-level Settings")
    lines.append("")
    doc, errors = generate_markdown_from_schema(schema, defs=defs)
    lines.append(doc)
    all_errors.extend(errors)

    # Generate documentation grouped by x-ui-group
    for group_name, models in sorted_groups:
        lines.append(f"## {group_name}")
        lines.append("")
        
        group_anchor = group_name.lower().replace(' ', '-').replace('&', 'and')
        lines.append(f'<a id="{group_anchor}"></a>')
        lines.append("")
        
        # Generate docs for each model in this group
        for _order, model_name, model_schema in models:
            union = discriminated_unions.get(model_name)
            definition_names = [branch["def_name"] for branch in union["branches"]] if union else [model_name]
            for name in definition_names:
                lines.append(f'<a id="{name.lower()}"></a>')
            lines.append("")
            doc, errors = generate_markdown_from_schema(
                model_schema,
                title_prefix="### ",
                defs=defs,
                union_context=union,
                model_name=model_name,
            )
            lines.append(doc)
            all_errors.extend(errors)
            lines.append("")
        
        lines.append("---")
        lines.append("")
    
    # Write to file
    output_path = repo_root / "SETTINGS.md"
    content = "\n".join(lines)
    output_path.write_text(content)
    
    print(f"Documentation saved to: {output_path}")
    print(f"Generated {len(lines)} lines of documentation")
    print(f"Documented {len(schema.get('properties', {}))} top-level fields")
    print(f"Documented {len(defs)} nested models")
    print(f"Organized into {len(grouped_models)} groups")
    
    # Report validation errors
    if all_errors:
        print(f"\n⚠️ WARNING: Found {len(all_errors)} validation errors:\n")
        for error in all_errors:
            print(f"  {error}")
        print("\n💡 Add Field(description='...') to fix these errors")
        sys.exit(1)
    
    print("\n✅ Documentation and schema generation complete!")
    print()
    print("Generated files:")
    print(f"  - 📄 {schema_path.name} - JSON Schema for IDE autocomplete and validation")
    print(f"  - 📄 {output_path.name} - User-friendly markdown documentation")
    sys.exit(0)


if __name__ == "__main__":
    main()
