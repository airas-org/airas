// OS の観測（os_trace.py）のテストで、見られる側になるプログラム。最初の引数で、することを選ぶ
#![allow(dead_code)]
use experiment::shapes::{halve, peek, repeat, scorer, small};
use experiment::ste::{decode, ste, Value};
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

#[derive(Debug, Clone)]
struct Settings {
    model: String,
    temperature: f64,
    top_k: Option<u32>,
    greedy: bool,
}

#[derive(Debug)]
enum Outcome {
    Scored(f64),
    Failed { reason: String, code: i32 },
    Skipped,
}

#[derive(Debug, Clone, Copy)]
enum Mode {
    Train,
    Test,
}

fn read_rows(path: &str) -> Result<Vec<Vec<f64>>, String> {
    let text = std::fs::read_to_string(path).map_err(|error| error.to_string())?;
    Ok(text.lines().map(|line| line.split(',').map(|cell| cell.parse().unwrap()).collect()).collect())
}

fn to_values(rows: &[Vec<f64>]) -> Vec<Vec<Value>> {
    rows.iter().map(|row| row.iter().map(|x| decode(x.to_bits())).collect()).collect()
}

fn write_result(path: &Path, score: f64, settings: &Settings) -> std::io::Result<()> {
    std::fs::write(path, format!("{score} {}", settings.model))
}

fn run_with(settings: Settings, mode: Mode) -> Outcome {
    match (settings.greedy, mode) {
        (true, Mode::Train) => Outcome::Scored(settings.temperature),
        (true, Mode::Test) => Outcome::Skipped,
        _ => Outcome::Failed { reason: format!("no {}", settings.model), code: -3 },
    }
}

fn first<T: Clone>(items: &[T]) -> Option<T> {
    items.first().cloned()
}

fn pair_of_floats(a: f64, b: f32) -> (f64, f32) {
    (a, b)
}
fn mixed_pair(a: u8, b: f64) -> (u8, f64) {
    (a, b)
}
fn small_and_large(a: u8, b: u64) -> (u8, u64) {
    (a, b)
}
fn three_bytes(a: u8) -> [u8; 3] {
    [a, a + 1, a + 2]
}
fn four_floats(a: f32) -> [f32; 4] {
    [a, a, a, 1.5]
}
fn wide(a: u128) -> u128 {
    a + 1
}
fn letter(a: char) -> char {
    a
}
fn nothing(_a: i16) {}
fn part(text: &str) -> &str {
    &text[1..]
}
fn boxed(a: u32) -> Box<u32> {
    Box::new(a)
}
fn checked(a: i64) -> Result<i64, String> {
    if a < 0 { Err(format!("負の数: {a}")) } else { Ok(a) }
}
fn checked_small(a: f64) -> Result<f64, u8> {
    if a < 0.0 { Err(7) } else { Ok(a) }
}
fn table(key: &str) -> HashMap<String, f64> {
    HashMap::from([(key.to_string(), 0.25), ("b".to_string(), 2.0)])
}
fn ordered(key: &str) -> BTreeMap<String, u32> {
    BTreeMap::from([(key.to_string(), 1), ("b".to_string(), 2)])
}
fn countdown(n: u32) -> u32 {
    if n == 0 { 0 } else { 1 + countdown(n - 1) }
}
fn breaks(n: usize) -> usize {
    let items = vec![1, 2, 3];
    items[n]
}
fn work(thread: u64, i: u64) -> u64 {
    thread * 1_000_000 + i
}

impl Settings {
    fn rename(&mut self, model: &str) -> PathBuf {
        self.model = model.to_string();
        Path::new("models").join(model)
    }
}

#[inline(always)]
fn embedded(a: u32) -> u32 {
    a + 1
}

fn write_metrics(value: f64) {
    std::fs::write("results/metrics.json", value.to_string()).unwrap();
}
fn read_answer() -> String {
    std::fs::read_to_string("reference/answer.txt").unwrap()
}
trait Files {
    fn save(&self, path: &str, text: &str);
}
struct Disk;
impl Files for Disk {
    fn save(&self, path: &str, text: &str) {
        std::fs::write(path, text).unwrap();
    }
}
fn write_through_wrapper<F: Files>(files: &F) {
    files.save("results/metrics.json", "3");
}
fn write_through_helper<F: Files>(files: &F) {
    write_through_wrapper(files);
}
fn write_then_panic() {
    write_metrics(0.5);
    panic!("書いた後の失敗");
}
fn leave_early() {
    write_metrics(1.0);
    std::process::exit(0);
}
fn outcomes() -> Vec<Outcome> {
    vec![Outcome::Scored(0.5), Outcome::Scored(0.75)]
}
fn bytes_of(text: &str) -> Vec<u8> {
    text.as_bytes().to_vec()
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    let count = |i: usize| arguments[i].parse::<u64>().unwrap();
    match arguments[1].as_str() {
        "shapes" => {
            let folder = Path::new(&arguments[2]);
            let input = folder.join("input.csv");
            let rows = read_rows(input.to_str().unwrap()).unwrap();
            let _ = read_rows("missing.csv");
            let values = to_values(&rows);
            let truth = to_values(&[vec![1.0, 2.0], vec![3.0, 5.0]]);
            ste(&values, &truth);
            let settings = Settings { model: "模型-a".to_string(), temperature: 0.75, top_k: Some(40), greedy: true };
            write_result(&folder.join("result.txt"), values.len() as f64, &settings).unwrap();
            let _ = write_result(Path::new("/nowhere/x"), 1.0, &settings);
            run_with(settings.clone(), Mode::Train);
            run_with(settings.clone(), Mode::Test);
            run_with(Settings { greedy: false, top_k: None, ..settings }, Mode::Test);
            first(&[3u32, 4]);
            first(&["x".to_string()]);
            first::<u64>(&[]);
            pair_of_floats(1.25, 2.5);
            mixed_pair(200, -0.5);
            small_and_large(9, u64::MAX);
            three_bytes(5);
            four_floats(0.5);
            wide(1u128 << 100);
            letter('字');
            nothing(-5);
            part("xyz");
            boxed(77);
            let _ = checked(12);
            let _ = checked(-1);
            let _ = checked_small(0.5);
            let _ = checked_small(-1.0);
            table("a");
            ordered("a");
            countdown(3);
            let _: Vec<f64> = vec![3.0, 5.0].into_iter().map(halve).collect();
            peek("答え");
            let _ = std::panic::catch_unwind(|| breaks(9));
            breaks(1);
        }
        "many" => {
            let mut total = 0;
            for i in 0..count(2) {
                total += work(0, i);
            }
            println!("{total}");
        }
        "inner" => println!("{} {}", repeat(count(2)), small(3)),
        "threads" => {
            let (threads, each) = (count(2), count(3));
            let total: u64 = std::thread::scope(|scope| {
                let handles: Vec<_> = (0..threads)
                    .map(|t| scope.spawn(move || (0..each).map(|i| work(t, i)).sum::<u64>()))
                    .collect();
                handles.into_iter().map(|handle| handle.join().unwrap()).sum()
            });
            println!("{total}");
        }
        "crates" => {
            // 1 つ目は、クレートと一緒にビルドされた関数。2 つ目は総称の関数で、中で、クレートのほかの関数を呼ぶ
            let sum = adler2::adler32_slice(b"Wikipedia");
            println!("{sum} {}", adler2::adler32(&b"Wikipedia"[..]).unwrap());
            for _ in 0..count(2) {
                adler2::adler32_slice(b"");
            }
        }
        "files" => {
            let _ = std::panic::catch_unwind(write_then_panic);
            // panic で抜けた後の書き込みは、main のもの
            std::fs::write("results/metrics.json", "{}").unwrap();
            read_answer();
            std::thread::spawn(|| write_metrics(2.0)).join().unwrap();
            write_through_wrapper(&Disk);
            write_through_helper(&Disk);
        }
        "children" => {
            let program = std::env::current_exe().unwrap();
            let children: Vec<_> = (0..3)
                .map(|i| std::process::Command::new(&program).args(["work", &i.to_string()]).spawn().unwrap())
                .collect();
            children.into_iter().for_each(|mut child| assert!(child.wait().unwrap().success()));
        }
        "work" => {
            work(count(2), 5);
        }
        "others" => {
            let mut settings = Settings { model: "a".to_string(), temperature: 0.0, top_k: None, greedy: false };
            settings.rename("b");
            scorer(3).score(7);
            embedded(count(1 + 1) as u32);
            bytes_of("ab");
            outcomes();
            leave_early();
        }
        _ => unreachable!(),
    }
}
