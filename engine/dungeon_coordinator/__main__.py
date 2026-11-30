"""Hermes thin coordinator entry point, independent of the legacy plugin runtime."""
import argparse
import json
import os
from .models import load_config


def main(argv=None, *, config_loader=None, service_factory=None):
    parser = argparse.ArgumentParser(prog='hermes-dungeon')
    parser.add_argument('--config')
    sub = parser.add_subparsers(dest='command')
    parser.set_defaults(command='serve', port=8090)
    for command in ('serve', 'boot'):
        server = sub.add_parser(command)
        server.add_argument('--port', type=int, default=8090)
    sub.add_parser('models')
    sub.add_parser('status')
    sub.add_parser('privacy-setup', help='Verify and configure the installed local privacy detector')
    chat = sub.add_parser('chat'); chat.add_argument('message')
    demo = sub.add_parser('demo'); demo.add_argument('--first', default='local-worker'); demo.add_argument('--second', default='local-reviewer')
    submit = sub.add_parser('submit'); submit.add_argument('cards', nargs='+'); submit.add_argument('--name', default='Dungeon'); submit.add_argument('--models', default='{}', help='JSON room-id to model-route mapping')
    submit.add_argument('--purpose', choices=('use', 'test'), default='use', help='Untested raw mission cards require explicit test mode')
    for command in ('pause', 'resume'):
        action = sub.add_parser(command); action.add_argument('job_id')
    args = parser.parse_args(argv)
    try:
        loader = config_loader or load_config
        if args.command == 'privacy-setup':
            from .privacy_setup import provision_privacy
            print(json.dumps(provision_privacy(args.config, loader), indent=2))
            return 0
        config = loader(args.config)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    from .service import DungeonService
    os.environ['DOCKER_CONTEXT'] = config['docker_context']
    if args.command == 'boot':
        from .autostart import ensure_engine
        ensure_engine(config)
    service = (service_factory(config, command=args.command) if service_factory else DungeonService(config))
    if args.command in ('serve', 'boot'):
        from .http_server import serve
        serve(service, args.port)
        return 0
    if args.command == 'status': result = service.status()
    elif args.command == 'models': result = service.models.available()
    elif args.command == 'chat': result = service.chat(args.message)
    elif args.command == 'demo': result = service.make_demo(args.first, args.second)
    elif args.command == 'submit': result = service.submit(args.cards, name=args.name, room_models=json.loads(args.models), execution_purpose=args.purpose)
    elif args.command == 'pause': result = service.pause(args.job_id)
    else: result = service.resume(args.job_id)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
