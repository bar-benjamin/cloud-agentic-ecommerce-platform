from shop_common.config import MessagingSettings


class Settings(MessagingSettings):
    # file:///data/order-events for a folder, s3://bucket/order-events for Amazon S3
    archive_url: str
