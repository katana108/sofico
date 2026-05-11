---
topic: "async-javascript-patterns"
source: "PNG image - JavaScript asynchronous programming patterns and concepts"
created: 2026-04-03
tags: ["concept", "pattern", "principle", "technique", "relationship"]
---

# Asynchronous JavaScript: Patterns & Core Concepts

Asynchronous programming in JavaScript allows code to perform long-running operations — such as network requests, file reading, or timers — without blocking the main execution thread. Understanding how JavaScript handles async operations is essential for building responsive, efficient applications.

## Key Concepts

- **Synchronous vs Asynchronous Execution:** Synchronous code runs line by line, each step blocking the next. Asynchronous code allows other operations to continue while waiting for a task to complete.

- **The Event Loop:** JavaScript is single-threaded, but the event loop enables non-blocking behavior. It continuously checks the call stack and the callback queue, pushing ready callbacks onto the stack when it is empty.

- **Callbacks:** The earliest async pattern. A function passed as an argument to another function, to be called once an async operation completes. Prone to "callback hell" when nested deeply.

- **Promises:** An object representing the eventual completion (or failure) of an async operation. A Promise exists in one of three states: *pending*, *fulfilled*, or *rejected*. Promises chain with `.then()` and `.catch()`, making async flow easier to read than nested callbacks.

- **Async/Await:** Syntactic sugar built on top of Promises. The `async` keyword marks a function as asynchronous; `await` pauses execution inside that function until a Promise resolves, without blocking the main thread. Makes async code look and read like synchronous code.

- **Promise Combinators:** Utility methods for handling multiple Promises simultaneously:
  - `Promise.all()` — waits for all promises to fulfill; rejects if any one fails.
  - `Promise.allSettled()` — waits for all promises to settle (fulfilled or rejected), never short-circuits.
  - `Promise.race()` — resolves or rejects as soon as the first promise settles.
  - `Promise.any()` — resolves with the first fulfilled promise; rejects only if all fail.

- **Error Handling:** In callbacks, errors are passed as the first argument (Node.js convention). In Promises, `.catch()` handles rejections. In async/await, `try...catch` blocks are used.

- **Microtask Queue vs Callback Queue:** Promise callbacks are placed in the *microtask queue*, which is processed before the regular callback (macrotask) queue. This affects the order of execution.

- **Fetch API:** A modern, Promise-based API for making HTTP requests in the browser, replacing the older XMLHttpRequest pattern.

---

## Anki Questions

### Recall

**Q1:** What are the three possible states of a JavaScript Promise?
**A1:** A Promise can be in one of three states: *pending* (the operation has not yet completed), *fulfilled* (the operation completed successfully), or *rejected* (the operation failed).

**Q2:** Which Promise combinator will reject immediately if any single Promise in the array fails?
**A2:** `Promise.all()` rejects as soon as any one of its input Promises is rejected, discarding the results of any others that may have succeeded.

**Q3:** What is the difference between the microtask queue and the callback (macrotask) queue in JavaScript?
**A3:** The microtask queue holds resolved Promise callbacks and is processed entirely before the callback queue. The callback queue holds tasks like `setTimeout` and I/O callbacks, which run after the microtask queue is empty.

**Q4:** What keyword must a function include in its declaration before `await` can be used inside it?
**A4:** The function must be declared with the `async` keyword (e.g., `async function fetchData()` or `const fetchData = async () => {}`).

---

### Explain

**Q5:** Why does deeply nesting callbacks lead to a problem known as "callback hell," and how do Promises address it?
**A5:** Deeply nested callbacks create code that grows horizontally, becoming difficult to read, debug, and maintain — each dependent step requires another level of nesting. Promises replace nesting with linear `.then()` chains, keeping async steps at the same indentation level and making the flow of logic easier to follow.

**Q6:** How does the event loop allow JavaScript to be non-blocking despite running on a single thread?
**A6:** The event loop offloads async operations (like timers or network requests) to browser or Node.js APIs. While those run in the background, JavaScript continues executing other code. When an async operation completes, its callback is placed in a queue, and the event loop pushes it onto the call stack only when the stack is empty.

**Q7:** What happens when an `await`ed Promise is rejected inside an `async` function that has no `try...catch` block?
**A7:** The rejection propagates as an unhandled Promise rejection. The `async` function itself returns a rejected Promise, which will cause an error if not caught by a `.catch()` on the calling side or handled by a surrounding `try...catch`.

**Q8:** Why would you choose `Promise.allSettled()` over `Promise.all()` when running multiple async operations?
**A8:** `Promise.allSettled()` is preferable when you need results from all operations regardless of whether some fail — for example, fetching data from multiple independent sources where partial failure is acceptable. `Promise.all()` would abort the entire batch on the first rejection, which is too strict in those cases.

---

### Apply

**Q9:** You need to fetch user data and then, using that data, fetch the user's orders. How would you structure this using async/await?
**A9:** Declare an `async` function, then use `await` sequentially: first `await fetch('/users/id')` to get user data, then use a value from that response in a second `await fetch('/orders?userId=...')`. Wrap both in a `try...catch` to handle network errors cleanly.

**Q10:** You are loading three independent images simultaneously and want to display all of them only when every image has loaded. Which Promise combinator would you use and why?
**A10:** Use `Promise.all([loadImage1, loadImage2, loadImage3])`. Since all three must succeed before displaying, `Promise.all()` is ideal — it resolves only when all three fulfill, and its result is an array of all resolved values in order.

**Q11:** You want to implement a timeout for a fetch request — if the fetch takes longer than 5 seconds, cancel it and show an error. How would you approach this with Promise combinators?
**A11:** Use `Promise.race([fetchRequest, timeoutPromise])`, where `timeoutPromise` is a Promise that rejects after 5 seconds (created with `setTimeout` inside a `new Promise`). Whichever settles first wins — if the timeout wins, the rejection triggers your error handling.

**Q12:** A colleague's async function returns a Promise but they are calling it without `await` and not chaining `.then()`. What is the likely consequence of this pattern?
**A12:** The function's result is silently ignored — any returned value or error goes unhandled. If the Promise rejects, it becomes an unhandled Promise rejection, which may crash the process in Node.js or log a warning in the browser. The code after the call will also not wait for the async work to finish.

---

### Connect

**Q13:** How does async/await relate to Promises — are they competing patterns or complementary ones?
**A13:** They are fully complementary. Async/await is syntactic sugar built directly on top of Promises; every `async` function implicitly returns a Promise, and `await` simply pauses execution until a Promise settles. You can mix both styles — for example, using `await` inside an `async` function while still using `Promise.all()` for concurrent operations.

**Q14:** How does the concept of the event loop connect to why `setTimeout(fn, 0)` does not execute a callback immediately, even with a zero-millisecond delay?
**A14:** Even with a delay of zero, `setTimeout` places its callback in the macrotask (callback) queue, not the call stack directly. The event loop will only move it to the call stack after the current synchronous code finishes and the microtask queue is fully drained. This is why `setTimeout(fn, 0)` always runs after synchronous code and after any resolved Promises.

**Q15:** How does the evolution from callbacks to Promises to async/await reflect a broader principle in software design?
**A15:** Each step reflects the principle of *abstraction for readability and maintainability*. Callbacks exposed raw asynchrony but created tangled nesting. Promises abstracted the flow into chainable steps. Async/await abstracted further, making async logic structurally resemble familiar synchronous code — reducing cognitive load while preserving the non-blocking nature underneath. Each layer built on the previous without replacing it.