from django.core.management.base import BaseCommand

from linkhub.models import CollectedPost
from linkhub.schedule import fill_schedules


class Command(BaseCommand):
    help = "늘봄허브 공고문에서 서류발표·면접·최종발표 날짜를 읽어 저장"

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="이미 읽은 공고도 다시 읽음 (직접 수정분 제외)")

    def handle(self, *args, **options):
        count = fill_schedules(CollectedPost.objects.all(), force=options["force"])
        self.stdout.write(f"{count}건 읽음")
