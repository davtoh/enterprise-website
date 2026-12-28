from custom_tags.utils import LoggerCommand, generate_key
from django.conf import settings as _settings
from django.core.exceptions import ImproperlyConfigured
import json
import os
import platform

# settings
PLATFORM = platform.system().upper()
DEFAULT_KEYS = {
  "SECRET_KEY": "",
  "DB_USER": "",
  "DB_PASS": "",
  "YANDEX_TRANSLATE_KEY": ""
}


def _apply_reverts(keys, revert_items, logger):
    """Restore keys from their OLD_<key> backups when present."""
    for k in revert_items:
        r = "OLD_" + k
        if r in keys:
            logger.info("reverting '{}' key".format(k))
            keys[k] = keys[r]
        else:
            logger.warning("cannot revert '{}' key".format(k))


def _parse_bool_flag(raw_value, parser):
    """Parse lowercase boolean string for --generate options."""
    if raw_value == "true":
        return True
    if raw_value == "false":
        return False
    parser.error("'{}' is not recognized as a boolean operation".format(raw_value))


def _apply_generated_keys(keys, provided_keys, generate_cmds, update, logger, parser):
    """Generate requested secret keys unless overridden by -k or already present."""
    conversions = [len, None, lambda x: _parse_bool_flag(x, parser)]
    for command in generate_cmds:
        k, parse = command[0], command[1:]
        if len(parse) > len(conversions):
            parser.error("command '{}' has more than 4 arguments".format(" ".join(command)))
        if k in provided_keys:
            logger.warning("'{}' key with -g replaced by -k option".format(k))
            continue
        if k in keys and not update:
            logger.warning("ignoring generation of '{}' key. Use --update to update.".format(k))
            continue
        for i, sub in enumerate(parse):
            if conversions[i] is not None:
                parse[i] = conversions[i](sub)
        logger.info("generating '{}' key".format(k))
        provided_keys[k] = generate_key(*parse)


def _apply_provided_keys(keys, provided_keys, update, logger):
    """Merge provided key/value pairs into keys with optional OLD_ backup."""
    for k, v in provided_keys.items():
        if keys.get(k):
            if update:
                logger.info("updating '{}' key".format(k))
                keys["OLD_" + k] = keys[k]
                keys[k] = v
            else:
                logger.warning("ignoring existent '{}' key. Use --update to update.".format(k))
        else:
            logger.info("adding '{}' key".format(k))
            keys[k] = v


def _prompt_fill_keys(keys, update):
    """Interactively prompt the operator for missing or updated secret values."""
    def fillout(k, v):
        if v:
            if update:
                ans = input("'{}':'{}' do you wish to change it? (y,n): ".format(k, v)).lower()
                if ans.startswith("y"):
                    keys[k] = input("Insert value for '{}': ".format(k))
        else:
            keys[k] = input("Insert value for '{}': ".format(k))

    for k, v in list(keys.items()):
        fillout(k, v)
    for k, v in [(k, v) for k, v in DEFAULT_KEYS.items() if k not in keys]:
        fillout(k, v)


def _write_restricted_json(fn, keys):
    """Write secret JSON with owner-only (0600) permissions."""
    fd = os.open(fn, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(keys, f)
    os.chmod(fn, 0o600)


def _register_cli_options(parser, default_path):
    """Register CLI flags for the secret_keys management command."""
    parser.add_argument('-f', '--fill', action='store_true', help='Fill all the fields asking the user to provide the data')
    parser.add_argument('-k', '--key', nargs=2, action='append', default=[], help='Add a key with its value. e.g. -k MY_KEY_1 MY_VALUE_1')
    parser.add_argument('-r', '--revert', nargs=1, action='append', default=[], help='Revert updated key cached with prefix "OLD_".')
    parser.add_argument('-g', '--generate', nargs="*", action='append', default=[], help='Generate key with arbitrary length and character set.')
    parser.add_argument('-p', '--path', action='store', default=default_path, help="Path to file. It is by default '{}'".format(default_path))
    parser.add_argument('-u', '--update', action='store_true', help='Update any key that has been already defined.')


def load_secret_file():
    """
    extract SECRET_FILE from settings
    """
    try:
        return _settings.SECRET_FILE
    except (ImproperlyConfigured, AttributeError):
        # called from an un-configured settings.py then create dummy value
        return "keys.json"


class Command(LoggerCommand):
    help = 'Create or manage generic {} file for settings.py sensitive data configuration' \
           '\n'.format(load_secret_file())
    requires_migrations_checks = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parser = None

    def add_arguments(self, parser):
        self.parser = parser
        _register_cli_options(parser, load_secret_file())

    def load_keys_file(self, fn, force=True):
        """
        loads {} file or creates it if does not exists.

        :param fn: file path
        :param force: True to force keys file generation if does not exits
        :return:
        """
        # print("Called from command line: {}".format(self._called_from_command_line))
        try:
            with open(fn, "r") as f:
                self.logger.info("loading secret keys file '{}'".format(fn))
                return json.load(f)
        except FileNotFoundError:
            if not force:
                raise
            self.logger.warning("secret keys file '{}' was not found and will be generated".format(fn))
            return self.generate_keys_file(fn)

    load_keys_file.__doc__ = load_keys_file.__doc__.format(load_secret_file())

    def generate_keys_file(self, fn, **keys):
        """
        Generate keys file with owner-only (0600) permissions.

        :param fn: path to keys file
        :param keys: dictionary updating de default keys
        :return: loaded keys
        """
        for k, v in DEFAULT_KEYS.items():
            if k not in keys:
                self.logger.info("adding default '{}' key".format(k))
                keys[k] = v

        if not keys.get("SECRET_KEY"):
            keys["SECRET_KEY"] = generate_key(50)

        self.logger.info("{} secret keys file '{}'".format(["creating", "updating"][os.path.exists(fn)], fn))
        _write_restricted_json(fn, keys)
        return keys

    def handle(self, *args, **options):
        fn = options['path']
        try:
            keys = self.load_keys_file(fn, force=False)
        except FileNotFoundError:
            keys = {}

        _apply_reverts(keys, options['revert'], self.logger)
        provided_keys = dict(options['key'])
        _apply_generated_keys(keys, provided_keys, options['generate'], options['update'], self.logger, self.parser)
        _apply_provided_keys(keys, provided_keys, options['update'], self.logger)
        if options['fill']:
            _prompt_fill_keys(keys, options['update'])

        self.generate_keys_file(fn, **keys)
