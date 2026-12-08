from django.core.management.base import BaseCommand

from linkhub.models import CollectedPost
from linkhub.school_location import clean_school_name, fill_locations, post_area


class Command(BaseCommand):
    help = "수집된 공고의 학교 위치(구·동)를 NEIS에서 가져와 저장"

    def handle(self, *args, **options):
        pairs = {(post_area(region), clean_school_name(name))
                 for region, name in CollectedPost.objects.values_list("region", "school_name")}
        self.stdout.write(f"학교 {len(pairs)}곳 중 {fill_locations(pairs)}곳 새로 저장")
