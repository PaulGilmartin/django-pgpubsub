from pgpubsub import StreamingListener
from pgpubsub.tests.channels import AuthorTriggerChannel


streaming_listener = StreamingListener(
    channels=[AuthorTriggerChannel],
)
