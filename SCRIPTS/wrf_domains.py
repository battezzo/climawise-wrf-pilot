from dataclasses import dataclass


@dataclass(frozen=True)
class Domain:
    spacing: int
    east_west: int
    north_south: int
    latitude: float
    longitude: float
    true_latitudes: tuple[float, float]
    icon_bounds: tuple[float, float, float, float]
    geography_bounds: tuple[float, float, float, float]
    geography_directory: str

    def projection(self):
        import cartopy.crs as ccrs
        globe = ccrs.Globe(semimajor_axis=6370000, semiminor_axis=6370000, ellipse=None)
        return ccrs.LambertConformal(
            central_longitude=self.longitude, central_latitude=self.latitude,
            standard_parallels=self.true_latitudes, cutoff=0, globe=globe,
        )


DOMAINS = {
    'oeste-pr-2500m': Domain(
        2500, 161, 161, -25.10, -54.05, (-25.10, -25.10),
        (-59, -49, -29, -21), (-61, -47, -31, -19), 'REGIONAL',
    ),
    'oeste-pr-3km': Domain(
        3000, 135, 135, -25.10, -54.05, (-25.10, -25.10),
        (-59, -49, -29, -21), (-61, -47, -31, -19), 'REGIONAL',
    ),
    'sp-sul-mg-3km': Domain(
        3000, 151, 121, -22.10, -46.50, (-21.0, -24.0),
        (-52, -41, -27, -17), (-53, -40, -28, -16), 'SP_SUL_MG_3KM',
    ),
    'sul-sudeste-3km': Domain(
        3000, 601, 571, -26.50, -50.50, (-21.0, -32.0),
        (-63, -38, -37, -16), (-65, -36, -39, -14), 'SUL_SUDESTE_3KM',
    ),
}
DEFAULT_DOMAIN = 'oeste-pr-2500m'

if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument('domain', choices=DOMAINS)
    parser.add_argument('field', choices=('geography_directory', 'spacing'))
    args = parser.parse_args()
    print(getattr(DOMAINS[args.domain], args.field))
