"""Download and verify the frozen Chinese image benchmarks."""
import argparse
import json
import tarfile
from pathlib import Path
from .io import rows, write_json, resolve_image, sha256
from .protocol import ORDER


def verify_benchmark_files(root):
    root = Path(root).resolve()
    manifest = json.loads((root / 'benchmarks/mvr15/manifest.json').read_text(encoding='utf-8'))
    if not manifest.get('upload_complete'):
        raise ValueError('Benchmark publication is incomplete.')
    for spec in manifest['files']:
        path = (root / spec['path']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Missing or unsafe benchmark asset: ' + spec['path'])
        if path.stat().st_size != spec['bytes'] or sha256(path) != spec['sha256']:
            raise ValueError('Benchmark asset checksum mismatch: ' + spec['path'])
    return manifest


def verify_benchmark_inputs(root, manifest):
    root = Path(root).resolve()
    folder = root / 'benchmarks/mvr15'
    images = {row['relative']: row for row in rows(folder / 'image_index.jsonl.gz')}
    if len(images) != manifest['unique_original_images']:
        raise ValueError('Incomplete benchmark image index.')
    for relative, spec in images.items():
        path = resolve_image(root, relative)
        if path.stat().st_size != spec['bytes'] or sha256(path) != spec['sha256']:
            raise ValueError('Restored benchmark image checksum mismatch: ' + relative)
    questions = list(rows(folder / 'inputs/questions.jsonl.gz'))
    ids = {q['id'] for q in questions}
    if len(questions) != len(ids) or len(ids) != 22964 or {q['source'] for q in questions} != set(ORDER):
        raise ValueError('Expected the complete final 15-benchmark question set.')
    from collections import Counter
    if dict(Counter(q['source'] for q in questions)) != manifest['primary_counts']:
        raise ValueError('Benchmark membership differs from the release manifest.')
    for language in manifest['languages']:
        heads = []
        for builder in ['dataset', 'rawgui']:
            heads.extend(rows(folder / ('inputs/' + builder + '_' + language + '.jsonl.gz')))
        if len(heads) != len(ids) or {h['id'] for h in heads} != ids:
            raise ValueError('Missing or duplicated frozen prompt heads: ' + language)
        for head in heads:
            if not head['head_token_ids']:
                raise ValueError('Empty frozen prompt: ' + head['id'])
            for name in head['images']:
                if name not in images:
                    raise ValueError('Prompt references an unindexed image: ' + name)
                resolve_image(root, name)
    result = {'passed': True, 'rows': len(ids), 'images': len(images),
              'languages': manifest['languages'], 'all_image_sha256_verified': True}
    write_json(folder / 'local_verification.json', result)
    return result


def extract_images(root):
    root = Path(root).resolve()
    archives = (root / 'benchmarks/mvr15/images/shards').glob('*.tar')
    for archive in sorted(archives):
        marker = archive.with_suffix('.extracted.json')
        if marker.exists():
            continue
        with tarfile.open(archive, 'r') as tf:
            for member in tf:
                destination = (root / member.name).resolve()
                if not destination.is_relative_to(root) or not member.isfile() or not member.name.startswith('images/'):
                    raise ValueError('Unsafe image archive member: ' + member.name)
                if destination.exists():
                    if destination.stat().st_size != member.size:
                        raise ValueError('Conflicting image: ' + member.name)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                stream = tf.extractfile(member)
                with destination.open('wb') as target:
                    while block := stream.read(1024**2):
                        target.write(block)
        write_json(marker, {'archive': archive.name, 'sha256': sha256(archive)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='liataynat/ZhiTu')
    parser.add_argument('--revision', default='4c4e833167ce49be2e6874b9ced8ece307c26696')
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--benchmarks-only', action='store_true', help='This evaluation bundle downloads only benchmark assets.')
    parser.add_argument('--local-only', action='store_true', help='Verify and extract already downloaded assets.')
    args = parser.parse_args()
    if not args.local_only:
        from huggingface_hub import hf_hub_download, snapshot_download
        name = 'benchmarks/mvr15/manifest.json'
        manifest_path = hf_hub_download(args.repo, filename=name, repo_type='model',
                                        revision=args.revision, local_dir=args.root)
        declared = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
        files = [spec['path'] for spec in declared['files']] + [name]
        snapshot_download(args.repo, repo_type='model', revision=args.revision,
                          local_dir=args.root, allow_patterns=files)
    manifest = verify_benchmark_files(args.root)
    extract_images(args.root)
    print(json.dumps(verify_benchmark_inputs(args.root, manifest)))


if __name__ == '__main__':
    main()
