"""Generate a local sample book from fixed example content using the production renderer."""
import asyncio
from html import escape
from io import BytesIO
from pathlib import Path
import sys
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import pdf_styles
from tools import pdf_design
from tools.pdf_generator import _render

EXAMPLES = [
    ("executive", "Create an executive PDF brief for a studio expansion proposal.", """
    <h1>A second room for the studio</h1>
    <p>Test a shared space for six Saturdays before committing to a lease. This gives the team a way to measure demand without paying for unused weekdays.</p>
    <h2>The choice</h2>
    <p>Our weekend workshops need a quiet room for demonstrations. The community hall has a small annex that can accommodate one group while the main studio stays open.</p>
    <table><tr><th>Option</th><th>Commitment</th><th>Trade-off</th></tr>
    <tr><td>Shared annex</td><td>Six Saturdays</td><td>Less flexibility on start times</td></tr>
    <tr><td>Dedicated space</td><td>One year</td><td>Higher fixed costs</td></tr></table>
    <h2>What to measure</h2><ul><li>Count how many additional places sell each week.</li>
    <li>Track room fees, setup time and equipment transport.</li><li>Ask instructors whether the second room helped students follow the demonstration.</li></ul>
    <aside><strong>Decision requested</strong><p>Approve the six-week pilot and review the results before signing a longer agreement.</p></aside>"""),
    ("travel", "Make a two-day travel itinerary PDF for a quiet weekend on the coast.", """
    <h1>A weekend by the water</h1>
    <p>Two slow days on a small stretch of coast. Leave the car at the guesthouse and explore the harbour, the headland and the village on foot.</p>
    <h2>Day 1 · Harbour and old town</h2>
    <ul><li><strong>09:00</strong> &nbsp; Start at the bakery and take breakfast to the harbour.</li>
    <li><strong>11:00</strong> &nbsp; Walk the old lanes, stopping at the print shop and pottery studio.</li>
    <li><strong>16:00</strong> &nbsp; Follow the promenade towards the lighthouse. Look back at the village from the first bend.</li></ul>
    <h2>Day 2 · The headland</h2>
    <ul><li><strong>08:30</strong> &nbsp; Pack a picnic and fill water bottles before leaving the village.</li>
    <li><strong>10:00</strong> &nbsp; Take the marked path to the viewpoint. Set aside time to sketch the coastline.</li>
    <li><strong>14:30</strong> &nbsp; Return by the garden trail for tea in the square.</li></ul>
    <aside><strong>Rainy day option</strong><p>Try a pottery class and a long lunch in the old town. Keep the harbour walk for a break in the weather.</p></aside>"""),
    ("culinary", "Turn my recipe into a printable PDF with ingredients and numbered steps.", """
    <h1>Lemon and herb couscous</h1><p>Serves four as a side · 15 minutes · One bowl</p>
    <p>Fine couscous takes on a lemon dressing while it is still warm. Cucumber and herbs give the finished dish a cool, fresh crunch.</p>
    <h2>Ingredients</h2><ul><li>1 cup instant couscous</li><li>1 cup hot vegetable stock</li>
    <li>2 tbsp olive oil</li><li>1 lemon, zest and juice</li><li>1 small cucumber, diced</li><li>3 spring onions, thinly sliced</li><li>½ cup chopped parsley</li><li>¼ cup torn mint leaves</li></ul>
    <h2>Method</h2><ol><li>Pour the stock over the couscous in a heatproof bowl. Cover and let it stand for five minutes, or follow the packet directions.</li>
    <li>Whisk the olive oil with the lemon zest and two tablespoons of juice.</li>
    <li>Fluff the grains with a fork. Fold in the dressing and leave the bowl uncovered until the grains cool.</li>
    <li>Add the cucumber, onions and herbs. Taste and finish with the remaining lemon juice if needed.</li></ol>
    <blockquote>For a sweeter variation, fold in a handful of finely diced dried apricots just before serving.</blockquote>"""),
    ("workbook", "Build a practice worksheet PDF about writing vivid scenes.", """
    <h1>Write a scene in five senses</h1>
    <p>By the end of this exercise you will have a short scene that puts the reader in a place they can picture.</p>
    <h2>01 &nbsp; Start with an ordinary place</h2><p>Imagine a bakery just before it opens. What can you hear through the door? How does the glass feel under your hand?</p>
    <aside><strong>Worked example</strong><p>The baker slid a metal tray onto the rack. A puff of warm air carried the smell of orange peel through the doorway.</p></aside>
    <h2>02 &nbsp; Draft your own scene</h2><ol><li>Pick a familiar place and a time of day.</li><li>Write down three sensations that belong there.</li><li>Use two of them in a scene of no more than fifty words.</li></ol>
    <h2>03 &nbsp; Check your draft</h2><ul><li>The reader can tell where the scene takes place.</li><li>Two different senses appear in the description.</li><li>An object or a person moves during the scene.</li><li>The last sentence adds something new.</li></ul>"""),
    ("finance", "Create a PDF budget report comparing planned and actual spending.", """
    <h1>Spring exhibition budget</h1><p>Illustrative figures · April to June · All amounts in USD</p>
    <h2>Expense summary</h2>
    <table><thead><tr><th>Category</th><th>Planned</th><th>Actual</th><th>Variance</th></tr></thead>
    <tbody><tr><td>Gallery hire</td><td>2,400</td><td>2,400</td><td>0</td></tr>
    <tr><td>Printing</td><td>1,250</td><td>1,080</td><td>-170</td></tr>
    <tr><td>Lighting</td><td>900</td><td>1,040</td><td>+140</td></tr>
    <tr><td>Transport</td><td>650</td><td>540</td><td>-110</td></tr>
    <tr><td>Opening night</td><td>800</td><td>720</td><td>-80</td></tr></tbody>
    <tfoot><tr><td>Total</td><td>6,000</td><td>5,780</td><td>-220</td></tr></tfoot></table>
    <h2>What changed</h2><p>Printing, transport and opening night came in $360 under plan. Two additional spotlights cost $140 more than expected, leaving the exhibition $220 under budget.</p>
    <h2>Reading the table</h2><p>Variance equals actual spending less planned spending. A negative figure means that category cost less than planned.</p>
    <aside><strong>Final position</strong><p>The exhibition used 96.3% of its planned budget.</p></aside>"""),
    ("research", "Format a short research report PDF with method, evidence and limitations.", """
    <h1>Finding a book by its cover</h1><p>An illustrative study of shelf labels in a community book exchange</p>
    <h2>Abstract</h2><p>This fictional pilot compares two ways to label a shelf of donated books. Readers found a target book more quickly with category labels, although the small sample limits what we can conclude.</p>
    <h2>Method</h2><p>Twelve readers each searched for two titles. One shelf used category names and the other used colour swatches. Six readers started with each shelf. A volunteer recorded the time between hearing the title and touching the correct book.</p>
    <h2>Results</h2><table><caption>Table 1. Illustrative search times and completion counts</caption>
    <tr><th>Label</th><th>Median search time</th><th>Found in one minute</th></tr>
    <tr><td>Category names</td><td>24 seconds</td><td>11 of 12</td></tr>
    <tr><td>Colour swatches</td><td>36 seconds</td><td>9 of 12</td></tr></table>
    <h2>Limitations</h2><p>The two titles may have differed in familiarity. A larger study should rotate titles between conditions and record how often participants use the exchange.</p>
    <h2>Next question</h2><p>Would a combination of text and colour help new visitors navigate a larger collection?</p>"""),
    ("technical", "Create a PDF developer reference with a Python example and a test.", """
    <h1>Group readings by station</h1><p>A small Python utility for preserving the order of readings as they arrive from several weather stations.</p>
    <h2>Input contract</h2><table><tr><th>Field</th><th>Type</th><th>Example</th></tr><tr><td>Station ID</td><td>String</td><td>west</td></tr><tr><td>Temperature</td><td>Number in degrees Celsius</td><td>18.5</td></tr></table>
    <h2>Implementation</h2><pre><code>def by_station(readings):
    groups = {}
    for station, value in readings:
        groups.setdefault(station, []).append(value)
    return groups</code></pre>
    <p>Each group holds its own list. The first reading creates the group and later readings append to it.</p>
    <h2>Check the result</h2><pre><code>rows = [("west", 18.5), ("east", 16), ("west", 19)]
assert by_station(rows) == {"west": [18.5, 19], "east": [16]}
assert by_station([]) == {}</code></pre>
    <aside><strong>Ordering</strong><p>Sort by timestamp before grouping if the input arrives out of order.</p></aside>"""),
    ("poster", "Design a one-page event flyer PDF for a neighbourhood print swap.", """
    <h1>The Sunday<br>Print Swap</h1>
    <p>Bring a print you made. Go home with a piece of someone else's world.</p>
    <h2>Sunday, 12 September</h2><p><strong>11 am to 3 pm &nbsp; · &nbsp; The Courtyard Studio</strong><br>Come for a quick exchange or stay for the whole afternoon.</p>
    <h2>What to bring</h2><p>Bring up to three unframed prints, no larger than A3. Photographs, linocuts and screen prints are all welcome. Sign the back and add a few words about the process.</p>
    <h2>New to printing?</h2><p>Join the free demonstration at noon. We will provide ink, paper and a set of hand-carved stamps.</p>
    <aside><strong>Free entry</strong><br>Collect a swap token at the studio door.</aside>"""),
    ("minimal", "Draft a short formal letter PDF with a clean print layout.", """
    <h1>Community garden access</h1><p>12 March 2026</p><p>Facilities Committee<br>North Lane Community Centre</p>
    <p>Dear Committee Members,</p>
    <p>I am writing on behalf of the garden volunteers to request access to the courtyard on Saturday mornings during the spring planting season.</p>
    <p>We would like to use the space from 9 am to noon, beginning on 4 April and ending on 30 May. Two volunteers will open the tool cupboard, supervise the session and return the keys to reception.</p>
    <p>Our first task is to move the seed trays into the raised beds. We also plan to label the herbs along the path so that visitors can identify them throughout the summer.</p>
    <p>Please let us know by 25 March whether these dates work for the centre. We can adjust the schedule around any existing bookings.</p>
    <p>Thank you for considering our request.</p><p>Yours sincerely,</p><p><strong>Sam Rivera</strong><br>Volunteer coordinator</p>"""),
    ("editorial", "Make an editorial PDF about the small pleasures of a morning walk.", """
    <h1>The life of a street at dawn</h1>
    <p>Walk the same few blocks before breakfast for a week. By Friday you will know the street by sound.</p>
    <h2>The first key</h2><p>The bakery opens before the buses start. A key rattles in the lock and the metal shutter goes up in three uneven pulls.</p>
    <h2>The first delivery</h2><p>Milk bottles knock together on the trolley. The driver leaves two crates at the café and wheels the empties back over the cobbles.</p>
    <h2>The first train</h2><p>A low hum arrives from behind the houses. For a moment the windows above the florist tremble in their frames.</p>
    <h2>The first greeting</h2><p>On Monday the man watering his roses nods. On Thursday he tells you which one he planted for his daughter.</p>
    <h2>The first bell</h2><p>A cyclist rings twice as she passes the corner. The dog at the front gate knows the signal and waits for a scratch behind the ears.</p>
    <h2>The walk home</h2><p>By seven, engines and conversation fill the gaps. You carry a warm loaf home under your arm.</p>
    <blockquote>Tomorrow, take the same route. Listen for the sound you missed.</blockquote>"""),
]


async def build():
    writer = PdfWriter()
    for index, (style, prompt, content) in enumerate(EXAMPLES, 1):
        selection = pdf_styles.request_style([{"role":"user", "content":prompt}])
        assert selection == style, (style, selection)
        sample = content + f'<hr><p><small><strong>{style.title()} style</strong> &nbsp; · &nbsp; {escape(prompt)}</small></p>'
        # Number these standalone samples as one book.
        css = pdf_design.STYLESHEET.replace('counter(page) "   /   " counter(pages)',
                                            f'"{index:02d}   /   {len(EXAMPLES)}"')
        with patch.object(pdf_design, "STYLESHEET", css):
            data, pages = await _render(sample, selection, "auto", None)
        assert pages == 1, style
        print(style, pages)
        writer.append(PdfReader(BytesIO(data)), outline_item=style.title(), import_outline=False)
    target = ROOT / "output" / "pdf" / "OpenChat-Style-Examples.pdf"
    target.parent.mkdir(exist_ok=True, parents=True)
    writer.add_metadata({"/Title": "OpenChat PDF styles and example prompts"})
    writer.write(target)


if __name__ == "__main__":
    asyncio.run(build())
