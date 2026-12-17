import { NextFunction, Request, Response, Router } from "express";

export abstract class BaseController {
  readonly router: Router = Router();

  protected handle(fn: (req: Request, res: Response) => Promise<void> | void) {
    return (req: Request, res: Response, next: NextFunction): void => {
      Promise.resolve(fn(req, res)).catch(next);
    };
  }
}
