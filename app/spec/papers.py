from dataclasses import dataclass


@dataclass(frozen=True)
class PaperSpec:
    map_id: str
    side: str
    width: int
    direction: str
    print_x: int
    print_span: tuple[int, int]


def parse_paper(data: object) -> PaperSpec:
    fields = {'map_id', 'side', 'width', 'direction', 'print_x', 'print_span'}
    if not isinstance(data, dict) or data.keys() != fields:
        raise ValueError('Each paper needs map_id, side, width, direction, print_x and print_span')
    map_id, side = data['map_id'], data['side']
    width, direction = data['width'], data['direction']
    print_x, span = data['print_x'], data['print_span']
    if not isinstance(map_id, str) or not map_id.strip():
        raise ValueError('map_id must be a nonempty string')
    if side not in ('left', 'right') or direction not in ('forward', 'reverse'):
        raise ValueError('Unknown paper side or feed direction')
    if type(width) is not int or width <= 0:
        raise ValueError('Paper width must be a positive integer')
    if type(print_x) is not int or not 0 <= print_x <= width:
        raise ValueError('Print position must lie on the paper')
    if (not isinstance(span, (list, tuple)) or len(span) != 2
            or any(type(value) is not int for value in span)
            or not 0 <= span[0] < span[1] <= width):
        raise ValueError('Print span must have two ordered integer endpoints on the paper')
    return PaperSpec(map_id, side, width, direction, print_x, tuple(span))
