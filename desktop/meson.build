project('utws-control',
  version: '0.2.0',  # muss zu VERSION in src/utws5/__init__.py passen (tests/test_packaging.py prüft das)
  meson_version: '>= 1.1.0',
)

app_id = 'io.github.omnidroid2995.TwsControl'
python = import('python').find_installation('python3')

# Das Python-Paket samt seiner Daten (Produktfoto, Stylesheet, eigene Symbole).
install_subdir('src/utws5',
  install_dir: python.get_install_dir(),
  exclude_directories: ['__pycache__', 'ui/__pycache__'],
)

configure_file(
  input: 'utws-control.in',
  output: 'utws-control',
  configuration: {'PYTHON': python.full_path()},
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_data('data' / app_id + '.desktop', install_dir: get_option('datadir') / 'applications')
install_data('data' / app_id + '.metainfo.xml', install_dir: get_option('datadir') / 'metainfo')
install_subdir('data/icons/hicolor', install_dir: get_option('datadir') / 'icons')

test('unit', python,
  args: ['-m', 'pytest', '-q', '-p', 'no:cacheprovider', meson.current_source_dir() / 'tests'],
  env: {'PYTHONDONTWRITEBYTECODE': '1'},
  timeout: 120,
)

desktop_file_validate = find_program('desktop-file-validate', required: false)
if desktop_file_validate.found()
  test('desktop-file', desktop_file_validate, args: [files('data' / app_id + '.desktop')])
endif
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('metainfo', appstreamcli,
    args: ['validate', '--no-net', files('data' / app_id + '.metainfo.xml')])
endif
