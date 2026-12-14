"""Pure physical layout of supplied, pinned Foo coupled release inputs.

No discovery, reads, execution, review, receipt generation or installation. Real
role enrollments and reader bindings are inputs; manifest-bound handoffs remain
outside this layout. Preserve measured custody and every unchanged anchor.
"""
import ast
from copy import deepcopy
from hashlib import sha256
from pathlib import Path, PurePosixPath

from uif.handoff_store import decode, digest, require
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import ROLES, UNCHANGED_ANCHOR_ROLES, _metadata, _path
from tools.delivery.assemble_foo_coupled_images import inventory_sha256
from tools.delivery.render_foo_control_entry_overlay import render as render_control

_CHANGED = ('native', 'control', 'probe', 'publisher', 'source', 'custody', 'installer')
_WRAPPED = _CHANGED[:-1]
_SERVICE = ('control', 'probe', 'publisher', 'source', 'custody', 'installer')
_SITE = 'venv/lib/python3.12/site-packages/'
_TOOLS = dict(probe='run_foo_probe_owner.py', source='run_foo_normal_source_owner.py',
              publisher='run_foo_normal_socket_owner.py', custody='run_foo_normal_socket_owner.py',
              installer='run_foo_install_owner.py')


def _pins(files):
    require(type(files) is dict and all(type(k) is str and type(v) is bytes and v for k,v in files.items()),
            'foo_layout_files')
    for name in files:
        require(not name.startswith('/') and '..' not in PurePosixPath(name).parts
                and str(PurePosixPath(name)) == name, 'foo_layout_member_name')
    return {key: sha256(value).hexdigest() for key,value in files.items()}


def source_files_sha256(files):
    return digest(_pins(files))


def _record(raw):
    return decode(raw, limit=16*1024*1024)


def _module(relative):
    require(relative.startswith('uif/') and relative.endswith('.py'), 'foo_layout_source_name')
    name = relative[:-3].replace('/', '.')
    return name[:-9] if name.endswith('.__init__') else name


def _table(raw):
    tree = ast.parse(raw)
    rows = [node.value for node in tree.body if isinstance(node, ast.Assign)
            and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == 'MODULES']
    require(len(rows) == 1, 'foo_layout_control_table')
    value = ast.literal_eval(rows[0])
    require(type(value) is dict, 'foo_layout_control_table')
    return value


def _imports(raw, relative, available):
    name = _module(relative)
    package = name if relative.endswith('/__init__.py') else name.rpartition('.')[0]
    dependencies, external = set(), set()
    for node in ast.walk(ast.parse(raw)):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split('.')
                require(node.level <= len(parts), 'foo_layout_relative_import')
                base = '.'.join(parts[:len(parts)-node.level+1])
                base += ('.' + node.module) if node.module else ''
            else:
                base = node.module or ''
            names = [base]
            names.extend(base + '.' + alias.name for alias in node.names
                         if base + '.' + alias.name in available)
        for imported in names:
            if imported == 'uif' or imported.startswith('uif.'):
                require(imported in available, 'foo_layout_missing_source:' + imported)
                dependencies.add(imported)
            elif imported:
                external.add(imported.split('.')[0])
    return dependencies, external


def build_layout(*, intent, predecessor_inventory, predecessor_inventory_sha256,
                 predecessor_direction, predecessor_units, role_files, role_manifest,
                 role_manifest_sha256, projected_files, projection, projection_sha256,
                 source_files, source_files_sha256, install_root, author_site_target,
                 custodies, held_readers, additional_readers, custody_reference=None, profile_commands=None,
                 successor_control=None):
    """Return additions/replacements/directions/unchanged_anchors/service_plan.

    Inputs are exact measured inventory and role/profile archives with their
    independent pins. source_files maps ``uif/...py`` to a complete supplied UIF
    source set (digest of its filename->SHA256 map). No checkout reads occur.
    install_root is the already declared role operation root. author_site_target
    must be the actual launcher literal, not a caller-selected substitute.

    custodies maps shared/service and all seven changed roles to exact new-file
    uid/gid/mode/acl. Enforce root ownership and non-executable read-only code;
    existing targets retain measured custody. held_readers[d]={raw,sha256} must
    be real isolated-readers/3 inputs with separate bootstrap and ordinary
    delivery installer units. additional_readers[d][role] is a list of explicit
    {target,raw,sha256,custody} reader artifacts; empty lists are explicit.

    additions declares absences requiring the existing custodian's measurement.
    replacements contains bytes for the offline assembler, not protected path
    references. service_plan is the actual eleven-unit plan per direction.
    Handoffs are paths only, not files, originals or capability attestations.
    Control's strict measured MODULES loader is extended to the supplied leaf
    closure; package table and loader code stay intact. Result pins are explicit.
    """
    require(type(intent) is HeldOverlayIntent and inventory_sha256(predecessor_inventory)
            == predecessor_inventory_sha256, 'foo_layout_inventory')
    require(digest(role_manifest) == role_manifest_sha256 and _pins(role_files) == role_manifest['files']
            and digest(role_manifest['files']) == role_manifest['payload_sha256']
            and role_manifest['schema'] == 'uif.foo-isolated-role-package/1'
            and role_manifest['operation_sha256'] == intent.operation_sha256, 'foo_layout_role_package')
    require(digest(projection) == projection_sha256 and _pins(projected_files) == projection['files']
            and projection['schema'] == 'uif.foo-coupled-profile-projection/1'
            and projection['operation_sha256'] == intent.operation_sha256
            and projection['held_intent_sha256'] == digest(intent.__dict__)
            and projection['role_manifest_sha256'] == role_manifest_sha256
            and projection['predecessor_inventory_sha256'] == predecessor_inventory_sha256,
            'foo_layout_projection')
    require(digest(_pins(source_files)) == source_files_sha256
            and all(key.startswith('uif/') and key.endswith('.py') for key in source_files),
            'foo_layout_source_pin')
    require(set(predecessor_direction['roles']) == set(predecessor_units) == set(ROLES)
            and predecessor_direction['release_sha256'] == intent.predecessor_release_sha256,
            'foo_layout_predecessor_bindings')
    install_root, author_site_target = _path(str(install_root)), _path(str(author_site_target))
    require(install_root.name == role_manifest['original_operation']
            and sha256(install_root.name.encode()).hexdigest() == intent.operation_sha256,
            'foo_layout_install_root')
    require(set(custodies) == {*_CHANGED, 'shared', 'service'}, 'foo_layout_custodies')
    for value in custodies.values():
        _metadata(value)
        require(not value['mode'] & 0o333, 'foo_layout_nonexecuting_custody')
    require(set(held_readers) == set(additional_readers) == {'forward','inverse'}, 'foo_layout_readers')
    prior = predecessor_inventory['members']
    profile_commands = {} if profile_commands is None else profile_commands
    require(type(profile_commands) is dict and set(profile_commands) <= {'custody','source'},
            'foo_layout_profile_commands')
    native_launcher = _path(predecessor_direction['roles']['native']['launcher'])
    native_site = native_launcher.parent / _SITE
    selector_target = predecessor_direction['selector']
    additions, replacements = {}, dict(forward={}, inverse={})
    directions = dict(predecessor=deepcopy(predecessor_direction))
    service_plan = dict(predecessor=deepcopy(predecessor_units))
    generated_control, outside = {}, {}
    original_control = prior[predecessor_direction['roles']['control']['launcher']]['image']['raw']
    original_table = _table(original_control)
    native_measured = {str(Path(target).relative_to(native_site)): row['image']['raw']
        for target,row in prior.items() if Path(target).is_relative_to(native_site)
        and row['image'] is not None and target.endswith('.py')
        and str(Path(target).relative_to(native_site)).startswith('uif/')}
    external_imports = set()

    def put(direction, target, raw, role, kind, custody_key=None):
        target = str(_path(str(target)))
        require(not target.endswith('/handoff.json') and type(raw) is bytes and raw,
                'foo_layout_handoff_or_empty')
        if target in prior:
            row = prior[target]
            require(row['image'] is not None, 'foo_layout_unknown_preimage')
            role,kind = row['role'],row['kind']
            custody = row['image']['custody']
        else:
            metadata = dict(role=role,kind=kind)
            require(target not in additions or additions[target] == metadata, 'foo_layout_target_identity')
            additions[target] = metadata
            custody = custodies[custody_key or role]
        image = dict(raw=raw,sha256=sha256(raw).hexdigest(),custody=deepcopy(custody))
        require(target not in replacements[direction] or replacements[direction][target] == image,
                'foo_layout_conflicting_target')
        replacements[direction][target] = image
        return target

    for direction,release in (('forward',intent.successor_release_sha256),('inverse',intent.inverse_release)):
        folder = install_root / direction
        bindings = deepcopy(predecessor_direction['roles'])
        reader = held_readers[direction]
        require(type(reader) is dict and set(reader) == {'raw','sha256'}
                and sha256(reader['raw']).hexdigest() == reader['sha256'], 'foo_layout_reader_pin')
        reader_row = _record(reader['raw'])
        ordinary_installer = predecessor_units['installer']['unit']
        require(reader_row['schema'] == 'uif.foo-isolated-readers/3'
                and reader_row['delivery_installer_unit'] == ordinary_installer
                and reader_row['installer_unit'] != ordinary_installer
                and reader_row['operation_sha256'] == intent.operation_sha256
                and reader_row['release_sha256'] == release, 'foo_layout_reader_scope')
        require(set(additional_readers[direction]) == set(_CHANGED), 'foo_layout_additional_readers')
        checkpoint = _record(role_files[direction+'/checkpoint.json'])
        require(checkpoint['installer_unit'] == reader_row['installer_unit'], 'foo_layout_checkpoint_installer')
        launch = role_files[direction+'/launch.py']
        selected_package = role_manifest[direction]
        require(selected_package['launcher_sha256'] == sha256(launch).hexdigest()
                and selected_package['author_site_sha256'] == sha256(role_files[direction+'/roles/native.py']).hexdigest(),
                'foo_layout_launch_pair')
        literals = {node.value for node in ast.walk(ast.parse(launch))
                    if isinstance(node,ast.Constant) and type(node.value) is str}
        require(str(native_launcher.parent) in literals and str(author_site_target.parent) in literals
                and author_site_target.name == 'ordinary_author_runtime_site.normal-v1.py',
                'foo_layout_launcher_locations')
        selected_sources = dict(source_files)
        native_overrides = {}
        for leaf,raw in role_files.items():
            for prefix in ('owners/src/', _SITE, direction+'/'+_SITE):
                if leaf.startswith(prefix):
                    relative = leaf[len(prefix):]
                    selected_sources[relative] = raw
                    native_overrides[relative] = raw
        # Only explicit package bootstrap overrides replace selected Native
        # bytes. Missing imports are filled from supplied source; measured
        # pinned dependency files are retained rather than repinned.
        # Cover the full explicitly supplied UIF namespace, including dynamic
        # leaf imports, without replacing any measured existing dependency.
        for relative,raw in source_files.items():
            if relative not in native_measured and relative not in native_overrides:
                native_overrides[relative] = raw
        native_selected = dict(native_measured, **native_overrides)
        candidates = dict(source_files, **native_selected)
        available = {_module(path):path for path in candidates}
        pending, visited = list(native_overrides), set()
        while pending:
            relative = pending.pop()
            if relative in visited:
                continue
            visited.add(relative)
            raw = native_selected.get(relative, source_files.get(relative))
            require(raw is not None, 'foo_layout_missing_native_source')
            dependencies, external = _imports(raw,relative,available)
            module = _module(relative)
            parent = module if relative.endswith('/__init__.py') else module.rpartition('.')[0]
            while parent:
                require(parent in available, 'foo_layout_missing_native_package:' + parent)
                package_relative = available[parent]
                require(package_relative.endswith('/__init__.py'), 'foo_layout_native_package')
                if package_relative != relative:
                    dependencies.add(parent)
                parent = parent.rpartition('.')[0]
            external_imports.update(external)
            if relative not in native_selected:
                native_overrides[relative] = raw
                native_selected[relative] = raw
            pending.extend(available[module] for module in dependencies)
        # The directional closure is a complete explicit source set, not a
        # runtime import guess. Preserve every file and validate static imports.
        selected_sources['uif/stokowski_cloudflare/ordinary_foo_control_site.py'] = role_files[direction+'/roles/control.py']
        available = {_module(path):path for path in selected_sources}
        for relative,raw in selected_sources.items():
            _,external = _imports(raw,relative,available)
            external_imports.update(external)
            put(direction,folder/'src'/relative,raw,'shared','code')
        for relative,raw in native_overrides.items():
            put(direction,native_site/relative,raw,'native','code')
        put(direction,native_launcher,launch,'native','code')
        put(direction,author_site_target,role_files[direction+'/roles/native.py'],'native','code')
        # Keep real generated startup and role enrollments at their literal paths.
        for leaf,raw in role_files.items():
            if leaf.startswith(direction+'/') and not leaf.startswith(direction+'/'+_SITE):
                suffix = leaf[len(direction)+1:]
                if suffix == 'launch.py':
                    continue
                role = suffix.split('/')[1].split('.')[0] if suffix.startswith('roles/') else 'native'
                kind = 'code' if suffix.endswith('.py') else ('startup' if suffix.startswith('roles/') or suffix in ('profile.json','checkpoint.json','native-launcher.json') else 'reader')
                if suffix == 'normal-owner.json':
                    role,kind = 'shared','configuration'
                put(direction,folder/suffix,raw,role,kind)
        owner_target = str(folder/'normal-owner.json')
        for role in _WRAPPED:
            enrollment = _record(role_files[direction+'/roles/'+role+'.json'])
            require(enrollment['installer_unit'] == reader_row['installer_unit']
                    and enrollment['role_unit'] == predecessor_units[role]['unit'],
                    'foo_layout_role_installer')
        handoffs = {role:_record(role_files[direction+'/roles/'+role+'.json'])['handoff_path'] for role in _WRAPPED}
        require(set(handoffs.values()) == {str(folder/'handoff.json')}, 'foo_layout_handoff_path')
        outside[direction] = handoffs
        control_map = {}
        for relative,raw in selected_sources.items():
            module = _module(relative)
            if relative.endswith('/__init__.py'):
                require(module in original_table and original_table[module]['package'],
                        'foo_layout_control_package:' + module)
                continue
            control_map[module] = dict(path=str(folder/'src'/relative),sha256=sha256(raw).hexdigest(),package=False)
        # Authenticate the supplied partial projection, then extend its strict
        # loader with the complete supplied source closure.
        projected_table = _table(projected_files[direction+'/control-entry.py'])
        projected_map = _record(projected_files[direction+'/import-map.json'])
        require(all(projected_table.get(module) == row for module,row in projected_map.items()),
                'foo_layout_projected_control_map')
        expected_partial = (render_control(original_control,expected_sha256=sha256(original_control).hexdigest(),
                            replacements=projected_map) if projected_map else original_control)
        require(projected_files[direction+'/control-entry.py'] == expected_partial,
                'foo_layout_projected_control_body')
        for module,row in projected_map.items():
            relative = str(Path(row['path']).relative_to(folder/'src'))
            require(relative in selected_sources and sha256(selected_sources[relative]).hexdigest() == row['sha256'],
                    'foo_layout_projected_control_bytes')
        for module,row in original_table.items():
            if module not in control_map:
                measured = prior.get(row['path'])
                require(measured is not None and measured['image'] is not None
                        and measured['image']['sha256'] == row['sha256'],
                        'foo_layout_control_retained_member:' + module)
        entry = render_control(original_control,expected_sha256=sha256(original_control).hexdigest(),replacements=control_map)
        generated_control[direction] = dict(raw=entry,sha256=sha256(entry).hexdigest(),modules=control_map)
        put(direction,folder/'tools/delivery/control.py',entry,'control','code')
        for role,leaf in _TOOLS.items():
            raw = (role_files[direction+'/roles/'+role+'.py'] if role != 'installer'
                   else role_files['owners/tools/delivery/'+leaf])
            put(direction,folder/'tools/delivery'/ (role+'.py'),raw,role,'code')
        selection = projected_files[direction+'/selection.json']
        selected = _record(selection)
        require(selected['stage'] == str(native_launcher.parent) and selected['release_sha256'] == release
                and selected['launcher_sha256'] == sha256(launch).hexdigest(), 'foo_layout_selection')
        put(direction,selector_target,selection,'shared','selector')
        # Every projected profile is retained; service aliases additionally land
        # at the explicit reviewed manager drop-in target.
        for leaf,raw in projected_files.items():
            if not leaf.startswith(direction+'/'):
                continue
            suffix = leaf[len(direction)+1:]
            if suffix in ('control-entry.py','import-map.json','held-readers.json'):
                continue
            role = next((r for r in _SERVICE if suffix == r+'.conf'),'shared')
            kind = 'service' if suffix.endswith('.conf') else 'reader'
            profile_roles = {'installer.json':('installer','startup'), 'probe.json':('probe','startup'),
                'probe-registration.json':('probe','reader'), 'control-site.py':('control','code'),
                'custody-profile.json':('custody','reader'),
                'source-metadata.json':('source','reader'), 'selection.json':('shared','selector')}
            role,kind = profile_roles.get(suffix,(role,kind))
            put(direction,folder/suffix,raw,role,kind,
                'service' if suffix.endswith('.conf') else role)
        units = deepcopy(predecessor_units)
        plan = _record(projected_files[direction+'/service-plan.json'])
        require(set(plan) == set(_SERVICE), 'foo_layout_six_units')
        for role,row in plan.items():
            require(row['predecessor_unit_sha256'] == predecessor_units[role]['execstart_sha256'],
                    'foo_layout_unit_preimage')
            target = _path(row['target'])
            require(target.parent == Path('/etc/systemd/system')/(units[role]['unit']+'.d')
                    and target.suffix == '.conf' and row['sha256'] == sha256(projected_files[direction+'/'+role+'.conf']).hexdigest(),
                    'foo_layout_unit_target')
            put(direction,target,projected_files[direction+'/'+role+'.conf'],role,'service','service')
            units[role]['execstart_sha256'] = row['effective_unit_sha256']
        for role in _CHANGED:
            binding = bindings[role]
            binding['launcher'] = str(native_launcher if role == 'native' else folder/'tools/delivery'/ (role+'.py'))
            binding['configuration'] = owner_target
            binding['startup'] = str(folder/('roles/'+role+'.json' if role != 'installer' else 'installer.json'))
            path = put(direction,folder/'readers'/(role+'.json'),reader['raw'],role,'reader')
            binding['readers'] = [path]
            for extra in additional_readers[direction][role]:
                require(type(extra) is dict and set(extra) == {'target','raw','sha256','custody'}
                        and sha256(extra['raw']).hexdigest() == extra['sha256'], 'foo_layout_extra_reader')
                _metadata(extra['custody'])
                extra_target = put(direction,extra['target'],extra['raw'],role,'reader')
                require(replacements[direction][extra_target]['custody'] == extra['custody'], 'foo_layout_extra_reader_custody')
                binding['readers'].append(extra_target)

        # The Probe needs its own process-owned listener. Only the selected
        # forward group can carry the matching Control enrollment.
        control_target = folder/'readers/successor-control.json'
        require(str(control_target) not in replacements[direction], 'foo_layout_control_override')
        runtime = [line for line in projected_files[direction+'/probe.conf'].decode('ascii').splitlines()
                   if line.startswith('RuntimeDirectory')]
        if direction == 'forward' and successor_control is not None:
            from tools.delivery.render_foo_successor_control import render_successor_control
            require(type(successor_control) is dict and set(successor_control) == {
                    'prospective_control','prospective_control_sha256','projects'}, 'foo_layout_control_input')
            roles = {r:_record(role_files['forward/roles/'+r+'.json']) for r in _WRAPPED}
            enrollment = render_successor_control(intent=intent,forward_reader=reader_row,
                forward_reader_sha256=reader['sha256'],role_enrollments=roles,checkpoint=checkpoint,
                **successor_control)
            name = 'uif-resume-'+intent.operation_sha256[:16]
            require(_record(enrollment)['socket'] == '/run/'+name+'/observer.sock'
                    and runtime == ['RuntimeDirectory='+name,'RuntimeDirectoryMode=0710',
                                    'RuntimeDirectoryPreserve=no'], 'foo_layout_control_listener')
            target = put(direction,control_target,enrollment,'control','reader')
            bindings['control']['readers'].append(target)
        else:
            require(not runtime,'foo_layout_control_listener')

        def selected_flag(command, flag, reason):
            require(command.count(flag) == 1 and command.index(flag)+1 < len(command)
                    and not any(token.startswith(flag+'=') for token in command), reason)
            return command[command.index(flag)+1]

        def paired_command(role, flag, path, raw, reason):
            command = projected_files[direction+'/'+role+'.conf'].decode('ascii').split()
            require(raw is not None and selected_flag(command,flag,reason) == path
                    and selected_flag(command,flag+'-sha256',reason) == sha256(raw).hexdigest()
                    and selected_flag(command,'--configuration',reason) == owner_target
                    and selected_flag(command,'--configuration-sha256',reason) == digest(selected_owner),
                    reason)
            return command

        prior_owner = _record(prior[predecessor_direction['configuration']]['image']['raw'])
        selected_owner = _record(role_files[direction+'/normal-owner.json'])
        def active_command(role, reason):
            from tools.delivery.render_foo_coupled_units import parse_effective_command
            from uif.stokowski_foo_isolation_effective import _unit_digest
            row = profile_commands.get(role)
            require(type(row) is dict and 'ExecStart' in row
                    and _unit_digest(row) == predecessor_units[role]['execstart_sha256'],reason)
            args = parse_effective_command(row['ExecStart'])['argv']
            require(selected_flag(args,'--configuration-sha256',reason) == digest(prior_owner),reason)
            return args

        def selected_record(args, option, reason):
            path = selected_flag(args,option,reason)
            require(path in prior and prior[path]['image'] is not None,reason)
            record = _record(prior[path]['image']['raw'])
            require(digest(record) == selected_flag(args,option+'-sha256',reason),reason)
            return record

        custody = projected_files.get(direction+'/custody-profile.json')
        command = projected_files[direction+'/custody.conf'].decode('ascii').split()
        if ('custody' in profile_commands or custody_reference is not None or custody is not None
                or any(arg.split('=')[0] in ('--custody-profile','--custody-profile-sha256') for arg in command)):
            from tools.delivery.render_foo_coupled_custody import render_custody_profile
            reason = 'foo_layout_custody_profile'
            active = active_command('custody',reason)
            old_profile = selected_record(active,'--custody-profile',reason)
            # The live writer path may have advanced since custody enrollment.
            # Authenticate archived bytes only against the active profile's original pin.
            require(type(custody_reference) is dict and set(custody_reference) == {'prior_launcher'}
                    and digest(custody_reference['prior_launcher']) ==
                    old_profile.get('writer_launcher_profile_sha256'),reason)
            target = str(folder/'custody-profile.json')
            paired_command('custody','--custody-profile',target,custody,reason)
            launcher = _record(role_files[direction+'/native-launcher.json'])
            require(launcher['custody_unit'] == units['custody']['unit'] and
                    custody == render_custody_profile(profile=old_profile,
                        prior_launcher=custody_reference['prior_launcher'],selected_launcher=launcher,
                        selected_launcher_path=str(folder/'native-launcher.json'),
                        prior_owner=prior_owner,selected_owner=selected_owner,selected_owner_path=owner_target),
                    reason)
            bindings['custody']['readers'].append(target)
        metadata = projected_files.get(direction+'/source-metadata.json')
        command = projected_files[direction+'/source.conf'].decode('ascii').split()
        if ('source' in profile_commands or metadata is not None or
                any(arg.split('=')[0] in ('--metadata','--metadata-sha256') for arg in command)):
            from tools.delivery.render_foo_coupled_profiles import render_source_metadata, validate_source_profile
            reason = 'foo_layout_source_metadata'
            active = active_command('source',reason)
            retained = selected_record(active,'--metadata',reason)
            profile = selected_record(active,'--profile',reason)
            validate_source_profile(profile=profile,metadata=retained,prior_owner=prior_owner)
            target = str(folder/'source-metadata.json')
            paired_command('source','--metadata',target,metadata,reason)
            require(profile['source_unit'] == units['source']['unit']
                    and all(selected_flag(command,opt,reason) == selected_flag(active,opt,reason)
                            for opt in ('--profile','--profile-sha256'))
                    and metadata == render_source_metadata(prior_owner=prior_owner,
                        selected_owner=selected_owner,metadata=retained,profile_sha256=digest(profile)),reason)
            bindings['source']['readers'].append(target)
        directory_descriptor = put(direction,install_root/'control-directory.json',
            role_files['control-directory.json'],'control','reader')
        bindings['control']['readers'].append(directory_descriptor)
        service_plan[direction] = units
        directions[direction] = dict(release_sha256=release,selector=selector_target,
                                     configuration=owner_target,roles=bindings)
    anchors = {}
    for role in UNCHANGED_ANCHOR_ROLES:
        targets = {target for target,row in prior.items() if row['role'] == role and row['image'] is not None}
        targets.add(predecessor_direction['roles'][role]['launcher'])
        require(all(target not in replacements[d] for target in targets for d in replacements),
                'foo_layout_anchor_mutation')
        anchors[role] = dict(members=sorted(targets),service_plan_sha256=predecessor_units[role]['execstart_sha256'])
    require(all(path not in additions and all(path not in rows for rows in replacements.values())
                for paths in outside.values() for path in paths.values()), 'foo_layout_handoff_cycle')
    return dict(additions=additions,replacements=replacements,directions=directions,
                unchanged_anchors=anchors,service_plan=service_plan,control_entries=generated_control,
                external_imports=sorted(external_imports),outside_manifest_handoffs=outside)
