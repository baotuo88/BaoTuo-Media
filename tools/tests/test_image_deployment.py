"""Offline deployment-contract checks; these do not build or run Docker."""
from copy import deepcopy
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


def read_yaml(path):
    return yaml.safe_load((ROOT / path).read_text(encoding='utf-8'))


class ImageDeploymentTests(unittest.TestCase):
    def test_image_configuration_preserves_runtime_contract(self):
        source = read_yaml('deploy/docker-compose.yml')
        images = deepcopy(read_yaml('deploy/docker-compose.images.yml'))
        self.assertIn('COMPOSE_PROJECT_NAME:?', images.pop('name'))
        for service in ('app', 'web', 'maintenance'):
            image = images['services'][service].pop('image')
            self.assertIn(f'/baotuo-media-{service}:', image)
            self.assertIn('IMAGE_TAG:?', image)
            source['services'][service].pop('build')
        # Covers environments, health checks, port bindings, volume mounts,
        # resource limits and isolated recovery settings (including future edits).
        self.assertEqual(source, images)

    def test_images_cannot_build_or_expose_database(self):
        compose = read_yaml('deploy/docker-compose.images.yml')
        for name, service in compose['services'].items():
            self.assertNotIn('build', service)
            self.assertNotIn('container_name', service)
            if name != 'web':
                self.assertNotIn('ports', service)
        self.assertEqual(compose['services']['web']['ports'],
                         ['127.0.0.1:${APP_PORT:-8096}:8080'])
        for volume in compose['volumes'].values():
            self.assertIsNone(volume)  # Compose project scopes every named volume.

    def test_nginx_hashed_assets_never_fall_back_to_spa_html(self):
        config = (ROOT / 'deploy/nginx.conf').read_text(encoding='utf-8')
        self.assertIn('location ^~ /assets/', config)
        self.assertRegex(config, r'location \^~ /assets/ \{[^}]*try_files \$uri =404;')
        self.assertRegex(config, r'location = /index\.html \{[^}]*add_header Cache-Control "no-store')
        self.assertIn('expires off;', config)
        self.assertNotIn('expires -1;', config)

    def test_publication_is_gated_by_verification(self):
        workflow = read_yaml('.github/workflows/phase0.yml')
        self.assertEqual(workflow['permissions'], {'contents': 'read'})
        publish = workflow['jobs']['publish']
        self.assertEqual(publish['needs'], 'verify')
        self.assertIn("github.event_name != 'pull_request'", publish['if'])
        self.assertIn("github.repository == 'baotuo88/BaoTuo-Media'", publish['if'])
        self.assertIn("github.ref == 'refs/heads/main'", publish['if'])
        self.assertEqual(publish['permissions'], {'contents': 'read', 'packages': 'write'})
        self.assertEqual(workflow['jobs']['deployment-bundle']['needs'], 'publish')
        promotion = workflow['jobs']['promote-stable']
        self.assertEqual(set(promotion['needs']), {'publish', 'deployment-bundle'})
        self.assertEqual(promotion['if'], "github.ref == 'refs/heads/main'")
        self.assertFalse(promotion['concurrency']['cancel-in-progress'])
        self.assertEqual(promotion['permissions'], {'contents': 'read', 'packages': 'write'})

    def test_every_published_target_exists_and_uses_same_revision(self):
        job = read_yaml('.github/workflows/phase0.yml')['jobs']['publish']
        dockerfile = (ROOT / 'deploy/Dockerfile').read_text(encoding='utf-8')
        targets = job['strategy']['matrix']['include']
        self.assertEqual({row['image'] for row in targets}, {'app', 'web', 'maintenance'})
        for row in targets:
            self.assertIn(f" AS {row['target']}\n", dockerfile)
        build = next(step for step in job['steps'] if step.get('id') == 'build')['with']
        self.assertTrue(build['push'])
        self.assertEqual(build['platforms'], 'linux/amd64,linux/arm64')
        metadata = next(step for step in job['steps'] if step.get('id') == 'meta')['with']
        self.assertIn('sha-${{ github.sha }}', metadata['tags'])
        self.assertEqual(metadata['flavor'], 'latest=false')
        self.assertNotIn('latest', metadata['tags'])

    def test_deployment_bundle_contains_no_credentials_or_application_data(self):
        job = read_yaml('.github/workflows/phase0.yml')['jobs']['deployment-bundle']
        upload = next(step for step in job['steps'] if step.get('with', {}).get('name', '').startswith('baotuo-deploy-'))
        paths = set(upload['with']['path'].splitlines())
        self.assertEqual(paths, {
            'deploy/docker-compose.images.yml', 'deploy/.env.example',
            'deploy/ops.sh', 'deploy/preflight.py', 'deploy/image-version.txt',
            'deploy/SHA256SUMS', 'docs/IMAGE_DEPLOYMENT.md', 'docs/DEPLOYMENT.md',
        })


    def test_quickstart_separates_secrets_and_initialization(self):
        services=read_yaml('docker-compose.yml')['services']
        self.assertEqual(services['init']['network_mode'],'none')
        self.assertEqual(services['db']['depends_on']['init']['condition'],'service_completed_successfully')
        for service in services.values():
            self.assertNotIn('build',service)
            self.assertNotIn('container_name',service)
        self.assertEqual(services['app']['environment']['AI_ALLOWED_BASE_URLS'],'')
        self.assertNotIn('ports',services['db'])
        self.assertNotIn('ports',services['app'])
        self.assertIn('app_secrets:/run/baotuo:ro',services['app']['volumes'])
        self.assertNotIn('ops_secrets:/run/baotuo:ro',services['app']['volumes'])
        self.assertIn('POSTGRES_PASSWORD_FILE',services['db']['environment'])
        compose=read_yaml('docker-compose.yml')
        versions=set()
        for name in ('init','app','web','maintenance'):
            image=services[name]['image']
            self.assertRegex(image,r'^ghcr\.io/baotuo88/baotuo-media-(app|web|maintenance):stable$')
            versions.add(image.rsplit(':',1)[1])
        self.assertEqual(len(versions),1)
        # ops is normally excluded from `compose pull`; refresh when it is invoked.
        self.assertEqual(services['maintenance']['pull_policy'], 'always')
        self.assertNotIn('IMAGE_TAG',(ROOT/'docker-compose.yml').read_text('utf-8'))
        for service in services.values():
            self.assertNotIn('env_file',service)
            for mount in service.get('volumes',[]):
                self.assertIsInstance(mount,str)
                self.assertIn(mount.split(':')[0],compose['volumes'])

    def test_quickstart_bundle_pins_all_images(self):
        import importlib.util
        import tempfile
        spec=importlib.util.spec_from_file_location('bundle',ROOT/'tools/quickstart_bundle.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)/'quickstart'
            module.build('a'*40,dest)
            compose=yaml.safe_load((dest/'docker-compose.yml').read_text('utf-8'))
            self.assertEqual(set(p.name for p in dest.iterdir()),{'docker-compose.yml'})
            for name in ('init','app','web','maintenance'):
                self.assertTrue(compose['services'][name]['image'].endswith(':sha-'+'a'*40))
            self.assertEqual(compose['services']['maintenance']['pull_policy'], 'missing')
            self.assertNotIn('IMAGE_TAG',(dest/'docker-compose.yml').read_text('utf-8'))
        job=read_yaml('.github/workflows/phase0.yml')['jobs']['deployment-bundle']
        upload=next(step for step in job['steps'] if step.get('with',{}).get('name','').startswith('baotuo-quickstart-'))
        self.assertEqual(upload['with']['path'],'quickstart/docker-compose.yml')

    def test_managed_source_override_preserves_existing_deployment(self):
        base = read_yaml('docker-compose.yml')
        overlay = read_yaml('docker-compose.source.yml')
        # Any added identity, mount, secret or environment setting needs review:
        # this overlay may only select application images and their build targets.
        self.assertEqual(set(overlay), {'services'})
        self.assertEqual(set(overlay['services']), {'init', 'app', 'web', 'maintenance'})
        dockerfile = (ROOT / 'deploy/Dockerfile').read_text('utf-8')
        for name, target in [('init', None), ('app', 'runtime'),
                             ('web', 'gateway'), ('maintenance', 'maintenance')]:
            service = overlay['services'][name]
            self.assertEqual(set(service), {'image', 'pull_policy'} | ({'build'} if target else set()))
            self.assertEqual(service['pull_policy'], 'never')
            part = 'app' if name == 'init' else name
            self.assertEqual(service['image'], f'baotuo-media-{part}:source')
            if target:
                self.assertEqual(service['build'], {
                    'context': '.', 'dockerfile': 'deploy/Dockerfile', 'target': target,
                })
                self.assertIn(f' AS {target}\n', dockerfile)
            self.assertIn(name, base['services'])
        self.assertEqual(overlay['services']['app']['image'], overlay['services']['init']['image'])


if __name__ == '__main__':
    unittest.main()
