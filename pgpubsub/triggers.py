import pgtrigger
from django.db.models import Model
from typing import cast


class Notify(pgtrigger.Trigger):
    """A trigger which notifies a channel"""

    def get_func(self, model: Model) -> str:
        return f'''
            {self._build_payload(model)}
            {self._pre_notify()}
            perform pg_notify('{self.name}', payload::text);
            RETURN NEW;
        '''

    def get_declare(self, model: Model) -> list[tuple[str, str]]:
        return [
            ('payload', 'JSONB'),
            ('notification_context_text', 'TEXT'),
        ]

    def _pre_notify(self) -> str:
        return ''

    def _build_payload(self, model: Model) -> str:
        model_cls = cast(type[Model], model)
        return f'''
            payload := '{{"app": "{model_cls._meta.app_label}", "model": "{model_cls.__name__}"}}'::jsonb;
            payload := jsonb_insert(payload, '{{old}}', COALESCE(to_jsonb(OLD), 'null'));
            payload := jsonb_insert(payload, '{{new}}', COALESCE(to_jsonb(NEW), 'null'));
            SELECT current_setting('pgpubsub.notification_context', True) INTO notification_context_text;
            IF COALESCE(notification_context_text, '') = '' THEN
                notification_context_text := '{{}}';
            END IF;
            payload := jsonb_insert(payload, '{{context}}', notification_context_text::jsonb);
        '''


class LockableNotify(Notify):
    def _pre_notify(self) -> str:
        return f'''
            INSERT INTO pgpubsub_notification (channel, payload)
            VALUES ('{self.name}', payload);
        '''
