#!/usr/bin/env bash

set -e

old_name="endcord"
new_name="donacord"

move_dir() {
    if [ ! -d "$1" ]; then
        echo "$1 not found, skipping"
        return 1
    fi
    if [ -e "$2" ]; then
        echo "$2 already exists, not moving $1"
        return 1
    fi
    mv "$1" "$2"
    echo "Moved $1 to $2"
}

case "$OSTYPE" in
    linux*)
        config_base="${XDG_CONFIG_HOME:-$HOME/.config}"
        cache_base="${XDG_CACHE_HOME:-$HOME/.cache}"
        config_path="$config_base/$new_name"
        old_config_path="$config_base/$old_name"
        cache_path="$cache_base/$new_name"
        old_cache_path="$cache_base/$old_name"
        ;;
    darwin*)
        config_path="$HOME/Library/Application Support/$new_name"
        old_config_path="$HOME/Library/Application Support/$old_name"
        cache_path="$HOME/Library/Caches/$new_name"
        old_cache_path="$HOME/Library/Caches/$old_name"
        ;;
    msys*|cygwin*)
        local_app_data="$(cygpath -u "$LOCALAPPDATA")"
        config_path="$local_app_data/$new_name"
        old_config_path="$local_app_data/$old_name"
        cache_path=""
        old_cache_path=""
        ;;
    *)
        echo "Unsupported platform: $OSTYPE" >&2
        exit 1
esac

# rename config dir
if move_dir "$old_config_path" "$config_path"; then
    rm -rf "$config_path/docs"
    rm -f "$config_path/$old_name.log"
    rm -f "$config_path/$old_name-prev.log"
    rm -f "$config_path/version.json"
fi

# rename cache dir
if [ -n "$old_cache_path" ]; then
    move_dir "$old_cache_path" "$cache_path" || true
fi

# move secrets
case "$OSTYPE" in
    linux*)
        if secret="$(secret-tool lookup service "$old_name")"; then
            printf '%s' "$secret" | secret-tool store --label="$new_name profiles" service "$new_name"
            secret-tool clear service "$old_name"
            echo "Secrets moved from $old_name to $new_name"
        else
            echo "No secrets found for $old_name"
        fi
        ;;
    darwin*)
        if secret="$(security find-generic-password -s "$old_name" -w)"; then
            security add-generic-password -s "$new_name" -a profiles -w "$secret" -U
            security delete-generic-password -s "$old_name" >/dev/null
            echo "Secrets moved from $old_name to $new_name"
        else
            echo "No secrets found for $old_name"
        fi
        ;;
    msys*|cygwin*)
        echo "Manual intervention is needed to move secrets on Windows"
esac

echo
echo "Extensions cannot not be migrated"
echo "Manual interverntion is needed: Uninstall all extensions and install new versions"
